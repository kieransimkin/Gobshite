"""Metadata-only worklist tests; no network or actual speaker recordings."""
from datetime import datetime, timezone
import json
import sqlite3

import pytest

from gobshite import street_interview_worklist as work
from gobshite import youtube_audio as audio
from gobshite.geezer_intake import yt_items
from gobshite.regional_sources import catalogue

CHANNEL='UCu5UrSeeXBxjh6ik7Y2SUPA'
SOURCE='billy-moore-street-interviews'


def row(video,title,published='2026-12-30T12:00:00+00:00',source=SOURCE):
    return dict(video_id=video,title=title,published=published,source_id=source,
                channel_id=CHANNEL,url='https://www.youtube.com/watch?v='+video)


def snapshot():
    return dict(schema='gobshite.synthesis-research-coverage.v1',truncated=False,
                training_authorized=False,excluded_other_qualification=0,
                qualification_sha256='a'*64,targets_sha256='b'*64,profiles_sha256='c'*64,
                regions={'north-west':{'approved_seconds':100},
                         'scotland':{'approved_seconds':10},
                         'yorkshire':{'approved_seconds':0}})


def test_gap_rank_dedup_unknown_and_existing():
    gaps=work.deficits(snapshot(),{'north-west':100,'scotland':100,'yorkshire':100,'east-anglia':100})
    assert gaps=={'north-west':0.,'scotland':.9,'yorkshire':1.}
    rows=[row('aaaaaaaaaaa','Manchester: interview'),row('bbbbbbbbbbb','Dundee: interview'),
          row('ccccccccccc','Leeds: interview','2026-12-01T12:00:00+00:00'),
          row('ddddddddddd','Norwich: interview'),row('eeeeeeeeeee','Unknown title'),
          row('bbbbbbbbbbb','Dundee: interview',source='another-source'),
          row('fffffffffff','York: interview')]
    report=work.rank(rows,gaps,existing={'fffffffffff'})
    assert [r['video_id'] for r in report['rows']]==[
        'ccccccccccc','bbbbbbbbbbb','ddddddddddd','aaaaaaaaaaa','eeeeeeeeeee']
    assert report['candidate_count']==5
    assert report['rows'][2]['relative_approved_duration_shortfall'] is None
    assert all(not r['accent_verified'] and not r['download_authorized'] for r in report['rows'])
    assert not report['training_authorized']


@pytest.mark.parametrize('change',[
    {'truncated':True},{'excluded_other_qualification':1},{'training_authorized':True},
    {'regions':{'scotland':{'approved_seconds':float('nan')}}}])
def test_unusable_coverage_rejected(change):
    with pytest.raises(ValueError):
        work.deficits({**snapshot(),**change},{'scotland':100})


def test_host_snapshot_pin_and_freshness(tmp_path,monkeypatch):
    workspace=tmp_path/'workspace';workspace.mkdir()
    source=tmp_path/'coverage.json'
    report=snapshot()
    source.write_text(json.dumps(report),encoding='utf-8')
    policy=tmp_path/'policy.json'
    obj=dict(schema=work.POLICY,coverage=str(source),coverage_sha256=audio.digest(report),
             observed_utc='2026-12-30T12:00:00+00:00',target_seconds={'scotland':100})
    policy.write_text(json.dumps(obj),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_PRIORITY',str(policy))
    now=datetime(2026,12,30,13,tzinfo=timezone.utc)
    assert work.coverage_policy(workspace,now=now)==({'scotland':.9},audio.digest(report),'available')
    assert work.coverage_policy(workspace,now=datetime(2027,1,8,tzinfo=timezone.utc))==({},None,'stale')
    obj['coverage_sha256']='0'*64
    policy.write_text(json.dumps(obj),encoding='utf-8')
    assert work.coverage_policy(workspace,now=now)==({},None,'invalid')


def test_verified_feed_title_is_optional_and_bound():
    data=f'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
      <yt:channelId>{CHANNEL}</yt:channelId><entry><yt:channelId>{CHANNEL}</yt:channelId>
      <yt:videoId>abcdefghijk</yt:videoId><title>LEEDS: synthetic</title>
      <published>2026-12-30T12:00:00+00:00</published></entry></feed>'''.encode()
    assert 'title' not in yt_items(CHANNEL,data)[0]
    item=yt_items(CHANNEL,data,include_title=True)[0]
    assert item['title']=='LEEDS: synthetic'
    with pytest.raises(ValueError):
        yt_items('UC'+'z'*22,data,include_title=True)


def test_title_persistence_bounds_and_rejects_wrong_channel(monkeypatch):
    db=sqlite3.connect(':memory:')
    db.execute('CREATE TABLE regional_youtube_titles (episode_id TEXT PRIMARY KEY,watch_id TEXT,video_id TEXT,channel_id TEXT,title TEXT,observed_utc TEXT)')
    known=work.channels({s['id']:s for s in catalogue()['sources']})
    monkeypatch.setattr(work,'MAX_STORED',1)
    item=row('abcdefghijk',' LEEDS:  synthetic ')
    work.remember(db,SOURCE,'watch',item,'episode',known,'now')
    assert db.execute('SELECT title FROM regional_youtube_titles').fetchone()[0]=='LEEDS: synthetic'
    work.remember(db,SOURCE,'watch',row('bbbbbbbbbbb','Dundee'),'another',known,'now')
    work.remember(db,SOURCE,'watch',{**item,'channel_id':'UC'+'z'*22,'title':'Wrong'},'episode',known,'now')
    assert db.execute('SELECT count(*) FROM regional_youtube_titles').fetchone()[0]==1
    assert db.execute('SELECT title FROM regional_youtube_titles').fetchone()[0]=='LEEDS: synthetic'
    work.remember(db,SOURCE,'watch',{**item,'title':'Dundee: updated'},'episode',known,'later')
    assert db.execute('SELECT title,observed_utc FROM regional_youtube_titles').fetchone()==('Dundee: updated','later')


def test_enabled_feed_populates_readonly_worklist(owned_tmp,monkeypatch):
    from test_daemon import running
    inventory=owned_tmp/'fixture-feeds.json'
    inventory.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{
        'street-fixture':{'source_id':SOURCE,
                          'url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,
                          'access_evidence':'Synthetic feed metadata fixture for regression only'}}}),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(inventory))
    monkeypatch.delenv('GOBSHITE_YOUTUBE_COLLECTION',raising=False)
    monkeypatch.delenv('GOBSHITE_YOUTUBE_PRIORITY',raising=False)
    with running(owned_tmp) as (client,service):
        service.regional.stop_event.set()
        service.regional.thread.join(10)
        service.regional.stop_event.clear()
        service.regional.fetch=lambda *args:([row('abcdefghijk','LEEDS: synthetic')],0)
        req=client.geezer_request
        base='/intake/regional'
        watch=req('POST',base+'/watches',data={'source_id':SOURCE,
                  'access_evidence':'Synthetic metadata only','feed_key':'street-fixture'})
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':True})
        assert service.regional.poll(watch['id'])['status']=='ok'
        report=req('GET',base+'/street-interviews')
        assert report['candidate_count']==1
        assert report['rows'][0]['candidate_region']=='yorkshire'
        assert report['coverage_status']=='not-configured'
        assert not report['download_authorized']
        assert not client.jobs()['jobs']
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':False})
        assert req('GET',base+'/street-interviews')['candidate_count']==0


@pytest.fixture
def automatic_feedback(tmp_path,monkeypatch):
    workspace=tmp_path/'workspace';workspace.mkdir()
    state=workspace/'.gobshite';state.mkdir()
    plan=tmp_path/'collection-plan.json'
    doc={'schema':'gobshite.synthesis-collection-plan.v1',
         'research_corpus':{'qualification_sha256':'a'*64}}
    plan.write_text(json.dumps(doc),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_SYNTHESIS_COLLECTION_PLAN',str(plan))
    monkeypatch.delenv('GOBSHITE_YOUTUBE_PRIORITY',raising=False)
    now=datetime(2026,12,30,13,tzinfo=timezone.utc)
    feedback={**snapshot(),'status':'ready','feedback_applied':True,
              'unindexed_approved_rows':0}
    report={'schema':'gobshite.synthesis-collection-coverage.v1',
            'plan_sha256':audio.digest(doc),'as_of_epoch':now.timestamp(),
            'research_corpus':feedback}
    path=state/'synthesis-collection-coverage.json'
    return workspace,state,plan,doc,now,report,path


def test_automatic_feedback_updates_video_order(automatic_feedback):
    workspace,state,_,_,now,report,path=automatic_feedback
    assert work.coverage_policy(workspace,state=state,now=now)==({},None,'awaiting-feedback')
    report['research_corpus']['regions']={'scotland':{'approved_seconds':0},
                                       'yorkshire':{'approved_seconds':1800}}
    path.write_text(json.dumps(report),encoding='utf-8')
    rows=[row('aaaaaaaaaaa','Dundee: interview'),row('bbbbbbbbbbb','Leeds: interview')]
    gaps,pin,status=work.coverage_policy(workspace,state=state,now=now)
    assert (gaps,pin,status)==({'scotland':1.,'yorkshire':.5},audio.digest(report),'available')
    assert work.rank(rows,gaps)['rows'][0]['video_id']=='aaaaaaaaaaa'
    # Newly approved Scotland audio changes priorities without editing policy.
    report['research_corpus']['regions']['scotland']['approved_seconds']=3600
    path.write_text(json.dumps(report),encoding='utf-8')
    gaps,pin,status=work.coverage_policy(workspace,state=state,now=now)
    assert work.rank(rows,gaps)['rows'][0]['video_id']=='bbbbbbbbbbb'
    assert 'east-anglia' not in gaps
    # Revocation/expiry is reflected when the controller next refreshes.
    report['research_corpus']['regions']['scotland']['approved_seconds']=0
    report['research_corpus']['excluded_revoked_or_expired']=1
    path.write_text(json.dumps(report),encoding='utf-8')
    gaps,_,_=work.coverage_policy(workspace,state=state,now=now)
    assert work.rank(rows,gaps)['rows'][0]['video_id']=='aaaaaaaaaaa'


@pytest.mark.parametrize('change,expected',[
    ('stale','stale'),('future','stale'),('changed-plan','invalid'),
    ('qualification','invalid'),('unindexed','invalid'),('mixed','invalid'),
    ('incomplete','incomplete'),('missing-profiles','invalid'),
    ('invalid-seconds','invalid'),('training','invalid')])
def test_automatic_feedback_fails_to_unknown(automatic_feedback,change,expected):
    workspace,state,plan,doc,now,report,path=automatic_feedback
    f=report['research_corpus']
    if change=='stale': report['as_of_epoch']-=8*86400
    elif change=='future': report['as_of_epoch']+=1
    elif change=='changed-plan':
        doc['interval_seconds']=120
        plan.write_text(json.dumps(doc),encoding='utf-8')
    elif change=='qualification': f['qualification_sha256']='d'*64
    elif change=='unindexed': f['unindexed_approved_rows']=1
    elif change=='mixed': f['excluded_other_qualification']=1
    elif change=='incomplete': f.update(status='incomplete',feedback_applied=False)
    elif change=='missing-profiles': del f['profiles_sha256']
    elif change=='invalid-seconds': f['regions']['scotland']['approved_seconds']=-1
    elif change=='training': f['training_authorized']=True
    path.write_text(json.dumps(report),encoding='utf-8')
    assert work.coverage_policy(workspace,state=state,now=now)==({},None,expected)


def test_explicit_snapshot_override_does_not_silently_fallback(automatic_feedback,monkeypatch):
    workspace,state,_,_,now,report,path=automatic_feedback
    path.write_text(json.dumps(report),encoding='utf-8')
    explicit=workspace.parent/'explicit.json'
    explicit.write_text('{}',encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_PRIORITY',str(explicit))
    assert work.coverage_policy(workspace,state=state,now=now)==({},None,'invalid')


def test_archive_snapshot_joins_live_worklist(owned_tmp,monkeypatch):
    from test_daemon import running
    from gobshite import youtube_catalogue as archive
    inventory=owned_tmp/'archive-feeds.json'
    inventory.write_text(json.dumps({'schema':'gobshite.regional-feeds.v1','feeds':{
        'street-fixture':{'source_id':SOURCE,
                          'url':'https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL,
                          'access_evidence':'Synthetic metadata-only archive fixture',
                          'archive_metadata':True}}}),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_REGIONAL_FEEDS',str(inventory))
    for name in ('GOBSHITE_YOUTUBE_COLLECTION','GOBSHITE_YOUTUBE_PRIORITY','GOBSHITE_SYNTHESIS_COLLECTION_PLAN'):
        monkeypatch.delenv(name,raising=False)
    with running(owned_tmp) as (client,service):
        service.regional.stop_event.set()
        service.regional.thread.join(10)
        service.regional.stop_event.clear()
        service.regional.fetch=lambda *args:([row('abcdefghijk','LEEDS: synthetic')],0)
        req=client.geezer_request
        base='/intake/regional'
        watch=req('POST',base+'/watches',data={'source_id':SOURCE,
                  'access_evidence':'Synthetic metadata only','feed_key':'street-fixture'})
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':True})
        assert service.regional.poll(watch['id'])['status']=='ok'
        def collect(channel,state,guard,*,start=1):
            guard()
            return 2,[('abcdefghijk',CHANNEL,'Dundee: stale',1),
                      ('zzzzzzzzzzz',CHANNEL,'Walking around Dundee',2)]
        assert archive.tick(service.regional,collect=collect)['status']=='archive-scanned'
        result=req('GET',base+'/street-interviews')
        assert result['candidate_count']==2
        assert result['rows'][0]['title']=='LEEDS: synthetic'
        assert result['rows'][1]['published'] is None
        assert result['rows'][1]['candidate_region']=='scotland'
        assert not client.jobs()['jobs']
        req('POST',base+'/watches/'+watch['id']+'/enable',data={'enabled':False})
        assert req('GET',base+'/street-interviews')['candidate_count']==0


def test_deep_archive_candidates_are_ranked_before_result_limit():
    rows=[{**row(f'{i:011d}','Unknown title',None),'catalogue_position':i+1}
          for i in range(work.MAX_CANDIDATES)]
    rows.append({**row('zzzzzzzzzzz','Walking around Dundee',None),
                 'catalogue_position':4501})
    result=work.rank(rows,{'scotland':1},limit=1)
    assert result['candidate_count']==len(rows)
    assert not result['candidate_scan_truncated']
    assert result['rows'][0]['video_id']=='zzzzzzzzzzz'


def test_publisher_feedback_uses_same_pinned_complete_snapshot(automatic_feedback):
    workspace,state,_,_,now,report,path=automatic_feedback
    feedback=report['research_corpus']
    feedback['regions']={'scotland':{'approved_seconds':0}}
    path.write_text(json.dumps(report),encoding='utf-8')
    def read():
        return work.automatic_coverage(state,workspace,now=now,publishers=True)
    assert read()==({},None,'awaiting-publisher-feedback')
    channel='UC'+'a'*22
    outcomes={'schema':'gobshite.youtube-publisher-outcomes.v1','complete':True,
              'training_authorized':False,'unenriched_approved_rows':0,
              'channel_limit_exceeded':False,'channels':{channel:{'scotland':{
                  'approved_clips':3,'approved_seconds':30.,'quality_seconds':20.,
                  'speech_quality_ge_08_seconds':10.}}}}
    feedback['youtube_publisher_outcomes']=outcomes
    feedback['regions']['scotland']['approved_seconds']=30.
    path.write_text(json.dumps(report),encoding='utf-8')
    bonus,pin,status=read()
    assert bonus=={channel:1991} and pin==audio.digest(report) and status=='available'
    outcomes['complete']=False
    path.write_text(json.dumps(report),encoding='utf-8')
    assert read()==({},None,'awaiting-publisher-feedback')
    # The base regional feedback is still usable while publisher enrichment catches up.
    assert work.coverage_policy(workspace,state=state,now=now)[2]=='available'
    outcomes['complete']=True
    outcomes['channels']={}
    path.write_text(json.dumps(report),encoding='utf-8')
    assert read()==({},audio.digest(report),'available')
    report['as_of_epoch']-=8*86400
    path.write_text(json.dumps(report),encoding='utf-8')
    assert read()==({},None,'stale')


def test_efficiency_bonus_uses_bound_audit_and_preserves_baseline(automatic_feedback,monkeypatch):
    from gobshite import youtube_efficiency_policy as policy
    from gobshite import youtube_efficiency_feedback as automatic
    workspace,state,_,_,now,report,path=automatic_feedback
    channel='UC'+'a'*22
    feedback=report['research_corpus']
    feedback['regions']={'scotland':{'approved_seconds':300.}}
    outcomes={'schema':'gobshite.youtube-publisher-outcomes.v1','complete':True,
        'training_authorized':False,'unenriched_approved_rows':0,
        'channel_limit_exceeded':False,'channels':{channel:{'scotland':{
            'approved_clips':8,'approved_seconds':300.,'quality_seconds':0.,
            'speech_quality_ge_08_seconds':0.}}}}
    feedback['youtube_publisher_outcomes']=outcomes
    inventory=workspace.parent/'youtube.json'
    doc={'schema':'gobshite.youtube-collection.v1','videos':[]}
    inventory.write_text(json.dumps(doc),encoding='utf-8')
    monkeypatch.setenv('GOBSHITE_YOUTUBE_COLLECTION',str(inventory))
    _,bound=automatic.binding(state,report['plan_sha256'],feedback['qualification_sha256'])
    audit={'schema':policy.AUDIT,'complete':True,'training_authorized':False,
        'cohort':'current-inventory-committed-receipts','channels':{channel:{
            'videos':3,'reviewed_videos':3,'pending':0,'approved':8,'rejected':2,
            'inactive_approved':0,'unverified_approved':0,'analysed_seconds':600.,
            'current_approved_seconds':300.}}}
    report['youtube_efficiency']=dict(schema=policy.SCHEMA,**bound,
        publisher_outcomes_sha256=audio.digest(outcomes),as_of_epoch=now.timestamp(),
        status='ready',training_authorized=False,audit=audit)
    def read():
        path.write_text(json.dumps(report),encoding='utf-8')
        return work.automatic_coverage(state,workspace,now=now,publishers=True)
    assert read()[0]=={channel:5500}
    report['youtube_efficiency']['as_of_epoch']-=policy.INTERVAL
    assert read()[0]=={channel:5000}
    report['youtube_efficiency']['as_of_epoch']=now.timestamp()
    outcomes['channels'][channel]['scotland']['quality_seconds']=1.
    assert read()[0]=={channel:5000} # changed approved corpus aggregate
    report['youtube_efficiency']['publisher_outcomes_sha256']=audio.digest(outcomes)
    assert read()[0]=={channel:5500}
    doc['videos']=['changed']
    inventory.write_text(json.dumps(doc),encoding='utf-8')
    assert read()[0]=={channel:5000}


def test_automatic_target_alias_coverage_preserves_discovery_demand(automatic_feedback):
    from gobshite import synthesis_target_diversity as diversity
    workspace,state,_,_,now,report,path=automatic_feedback
    feedback=report['research_corpus']
    def regional():
        return {'approved_seconds':3600.,'approved_clips':120,
                'targets':{'phone':{'target_clips':2,'count_basis':'provisional-acoustic',
                                    'provisional_acoustic_clips':120}}}
    feedback['regions']={'scotland':regional(),'yorkshire':regional()}
    coverage={'schema':diversity.SCHEMA,'targets_sha256':feedback['targets_sha256'],
              'training_authorized':False,'regions':{
                  'scotland':{'phone':{'alias_target':2,'observed_aliases_capped':1}},
                  'yorkshire':{'phone':{'alias_target':2,'observed_aliases_capped':2}}}}
    feedback['target_alias_coverage']=coverage
    def read():
        path.write_text(json.dumps(report),encoding='utf-8')
        return work.coverage_policy(workspace,state=state,now=now)
    gaps,pin,status=read()
    assert gaps=={'scotland':.25,'yorkshire':0.}
    assert pin==audio.digest(report) and status=='available'
    rows=[row('bbbbbbbbbbb','Leeds: interview'),row('aaaaaaaaaaa','Dundee: interview')]
    assert work.rank(rows,gaps)['rows'][0]['video_id']=='aaaaaaaaaaa'
    coverage['regions']['scotland']['phone']['observed_aliases_capped']=2
    assert read()[0]=={'scotland':0.,'yorkshire':0.}
    coverage['targets_sha256']='f'*64
    assert read()[0]=={'scotland':0.,'yorkshire':0.}


def test_licensed_duration_feedback_uses_same_snapshot_without_alias_bonus(automatic_feedback,monkeypatch):
    from gobshite import licensed_speech_priority as priority
    from gobshite import synthesis_target_diversity as diversity
    workspace,state,_,_,now,report,path=automatic_feedback
    # The fixture's daemon state is the normal workspace .gobshite directory.
    assert state==workspace/'.gobshite'
    report['research_corpus']['regions']={'scotland':{'approved_seconds':0},
                                         'yorkshire':{'approved_seconds':1800}}
    report['research_corpus']['target_alias_coverage']={}
    monkeypatch.setattr(diversity,'gaps',lambda *args:{'scotland':1.})
    monkeypatch.setattr(diversity,'combine',lambda *args:{'scotland':2.})
    path.write_text(json.dumps(report),encoding='utf-8')
    assert work.automatic_coverage(state,workspace,now=now)[0]=={'scotland':2.}
    assert priority.coverage_feedback(workspace,now=now)==(
        {'scotland':1.,'yorkshire':.5},audio.digest(report),'available')
    report['as_of_epoch']-=8*86400
    path.write_text(json.dumps(report),encoding='utf-8')
    assert priority.coverage_feedback(workspace,now=now)==({},None,'stale')
