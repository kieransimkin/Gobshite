"""Authenticated private registry resources, separate from the job history."""
from .daemon_ops import workspace_path

ROUTES = {
    'GET /v1/geezers/clips/settings': 'Read persistent acoustic candidate generation policy',
    'POST /v1/geezers/clips/settings': 'Explicitly opt in to automatic local acoustic candidate generation',
    'GET /v1/geezers/clips': 'List reference-only audio clips; dialect, sample_id, after, limit',
    'GET /v1/geezers/clips/grants': 'List audio retention permissions; speaker optional',
    'POST /v1/geezers/clips/grants': 'Record separate audio retention permission for exact recording and attributed range',
    'DELETE /v1/geezers/clips/grants/{id}': 'Revoke audio retention permission and purge its clips',
    'GET /v1/geezers/clips/{id}/audio': 'Authenticated, integrity-checked original PCM WAV clip',
    'POST /v1/geezers/clips/{id}/review': 'Record a listening review',
    'DELETE /v1/geezers/clips/{id}': 'Erase clip bytes and retain a tombstone',
    'POST /v1/geezers/clips/purge': 'Remove expired or ineligible clip bytes',
    'GET /v1/geezers': 'List nominations and current certification summaries; optional dialect',
    'POST /v1/geezers': 'Nominate a contributor alias',
    'GET /v1/geezers/certifications': 'List certifications; optional speaker',
    'POST /v1/geezers/{speaker}/certifications': 'Certify a nominated dialect',
    'DELETE /v1/geezers/certifications/{id}': 'Withdraw certification',
    'GET /v1/geezers/grants': 'List source permissions; optional speaker',
    'POST /v1/geezers/grants': 'Record explicit source training rights',
    'DELETE /v1/geezers/grants/{id}': 'Revoke source permission',
    'GET /v1/geezers/samples': 'Page sample metadata; speaker, dialect, status, after, limit',
    'POST /v1/geezers/samples': 'Ingest an attributed, permitted transcript segment',
    'GET /v1/geezers/samples/{id}': 'Read sample and current review',
    'POST /v1/geezers/samples/{id}/review': 'Review a sample and optionally record a neutral counterpart',
    'DELETE /v1/geezers/samples/{id}': 'Erase sample text and retain a deduplication tombstone',
    'POST /v1/geezers/audit': 'Revalidate an unchanged export against current rights and review revisions',
    'POST /v1/geezers/export': 'Export approved speech or pending paired rows into workspace',
    'GET /v1/geezers/intake/radio-discovery/status': 'Metadata-only confirmed-studio station watch status',
    'GET /v1/geezers/intake/regional/youtube-api-metadata': 'Expiring public YouTube Data API metadata (no capture grant)',
    'GET /v1/geezers/intake/regional/status': 'Scheduler status and counts',
    'GET /v1/geezers/intake/regional/settings': 'Persistent job budget and automatic pair policy',
    'POST /v1/geezers/intake/regional/settings': 'Set automatic neutral-pair policy and daily job cap',
    'GET /v1/geezers/intake/regional/watches': 'List publisher-level watches',
    'POST /v1/geezers/intake/regional/watches': 'Create disabled publisher watch',
    'POST /v1/geezers/intake/regional/watches/{id}/enable': 'Enable or disable periodic discovery and intake',
    'POST /v1/geezers/intake/regional/watches/{id}/poll': 'Poll one enabled due publisher watch',
    'GET /v1/geezers/intake/regional/street-interviews': 'Rank discovered street interview videos for review; optional limit',
    'GET /v1/geezers/intake/regional/episodes': 'Page discovery references and episode source keys',
    'GET /v1/geezers/intake/regional/plans': 'Page segment plans and corresponding job states',
    'GET /v1/geezers/intake/media': 'List approved media receipts; optional item_id',
    'DELETE /v1/geezers/intake/media/{id}': 'Erase approved media file while service is idle',
    'GET /v1/geezers/intake/regional-sources': 'Research catalogue of local broadcasters, interviews and archives; optional dialect, kind, evidence',
    'GET /v1/geezers/intake/regional-source-coverage': 'Audit regional research and radio leads; no verified training samples',
    'GET /v1/geezers/intake/profile-coverage': 'Profile research coverage of every nomination',
    'GET /v1/geezers/intake/pair-queue': 'Eligible approved speech lacking a current neutral proposal; optional dialect',
    'GET /v1/geezers/intake/pair-proposals': 'Read current eligible pending neutral counterparts by sample_id',
    'GET /v1/geezers/intake/profiles': 'Research leads for official public publication profiles',
    'GET /v1/geezers/intake/watches': 'List registered public source watches',
    'POST /v1/geezers/intake/watches': 'Register a verified public profile and approved access method (disabled initially)',
    'POST /v1/geezers/intake/watches/{id}/enable': 'Enable or disable publication polling',
    'POST /v1/geezers/intake/watches/{id}/poll': 'Poll one enabled watch when due',
    'GET /v1/geezers/intake/items': 'List discovered public publication metadata',
    'POST /v1/geezers/intake/items/{id}/segments': 'Ingest a permitted, speaker-attributed transcript',
    'POST /v1/geezers/intake/segments/import': 'Bulk ingest up to 100 attributed segments; per-row outcomes',
    'GET /v1/geezers/intake/suggestions': 'Review leads from approved samples across distinct speakers',
}


def dispatch(service, method, path, q, body):
    r = service.geezers
    tail = path.removeprefix('/v1/geezers')
    if tail=='/clips' or tail.startswith('/clips/'):
        return dispatch_clips(service.clips,method,tail.removeprefix('/clips'),q,body)
    if tail == '/intake/radio-discovery/status' and method == 'GET' and not q:
        return 200, service.radio_discovery.status()
    if tail.startswith('/intake/regional/'):
        return dispatch_regional(service.regional,method,tail.removeprefix('/intake/regional'),q,body)
    if method=='GET' and tail=='/intake/pair-queue' and set(q)<={'dialect','after','limit'}:
        return 200,service.pair_proposals.queue(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    if method=='GET' and tail=='/intake/pair-proposals' and 'sample_id' in q and set(q)<={'sample_id','limit'}:
        return 200,service.pair_proposals.list(q['sample_id'],limit=int(q.get('limit',20)))
    if method=='GET' and tail=='/intake/media' and set(q)<={'item_id'}:
        return 200,service.media.list(**q)
    if method=='DELETE' and tail.startswith('/intake/media/') and not q:
        with service.idle_files():
            return 200,service.media.delete(tail.removeprefix('/intake/media/'))
    if tail.startswith('/intake/'):
        return dispatch_intake(service.intake, method, tail.removeprefix('/intake'), q, body)
    if method == 'GET' and tail == '/schema' and not q:
        return 200, {'routes': ROUTES}
    if method == 'GET' and not tail and set(q) <= {'dialect'}:
        return 200, r.list(**q)
    if method == 'POST' and not tail and not q:
        return 201, r.nominate(**body())
    if method == 'GET' and tail in ('/certifications','/grants') and set(q) <= {'speaker'}:
        return 200, (r.certifications if tail=='/certifications' else r.grants)(**q)
    if method == 'POST' and tail == '/grants' and not q:
        return 201, r.grant(**body())
    if method == 'GET' and tail == '/samples' and set(q) <= {'speaker','dialect','status','after','limit'}:
        return 200, r.samples(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    if method == 'POST' and tail == '/samples' and not q:
        values=body()
        if 'audio_analysis' in values: raise ValueError('Audio analysis evidence is produced by the queued StemLab operation')
        return 200, r.ingest(**values)
    if method == 'POST' and tail in ('/export','/audit') and not q:
        values = body(); path = values.pop('path')
        with service.idle_files():
            result = (r.export if tail=='/export' else r.audit)(workspace_path(service.root,path),**values)
        return (201 if tail=='/export' else 200), {**result,'path':path}
    parts=tail.split('/')[1:]
    if not q and len(parts)==2 and parts[1]=='certifications' and method=='POST':
        return 201,r.certify(parts[0],**body())
    if not q and len(parts)==2 and method=='DELETE' and parts[0] in ('certifications','grants','samples'):
        return 200,{'certifications':r.withdraw,'grants':r.revoke,'samples':r.delete}[parts[0]](parts[1])
    if not q and len(parts)==2 and method=='GET' and parts[0]=='samples':
        return 200,r.sample(parts[1])
    if not q and len(parts)==3 and parts[0]=='samples' and parts[2]=='review' and method=='POST':
        return 200,r.review(parts[1],**body())
    raise FileNotFoundError('Unknown registry resource')


def dispatch_intake(intake, method, tail, q, body):
    from .geezer_intake import profile_leads, profile_coverage
    if method=='GET' and tail=='/regional-sources' and set(q)<={'dialect','kind','evidence'}:
        from .regional_sources import source_list
        return 200,source_list(**q)
    if method=='GET' and tail=='/regional-source-coverage' and not q:
        from .regional_sources import coverage
        return 200,coverage()
    if method=='GET' and tail=='/profile-coverage' and not q:
        return 200,profile_coverage()
    if method=='GET' and tail=='/profiles' and set(q)<={'speaker'}:
        return 200,[p for p in profile_leads() if not q or p['speaker']==q['speaker']]
    if method=='GET' and tail=='/watches' and set(q)<={'speaker'}:
        return 200,intake.watches(**q)
    if method=='POST' and tail=='/watches' and not q:
        return 201,intake.create(**body())
    if method=='GET' and tail=='/items' and set(q)<={'speaker','watch_id','after','limit'}:
        return 200,intake.items(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    if method=='POST' and tail=='/segments/import' and not q:
        values=body()
        if set(values)!={'segments'}: raise ValueError('Expected segments')
        return 200,intake.ingest_many(values['segments'])
    if method=='GET' and tail=='/suggestions' and 'dialect' in q and set(q)<={'dialect','limit'}:
        return 200,intake.suggestions(q['dialect'],limit=int(q.get('limit',30)))
    parts=tail.split('/')[1:]
    if len(parts)==3 and method=='POST' and not q:
        if parts[0]=='watches' and parts[2]=='enable':
            return 200,intake.enable(parts[1],**body())
        if parts[0]=='watches' and parts[2]=='poll':
            if body(): raise ValueError('Poll takes an empty JSON object')
            return 200,intake.poll(parts[1])
        if parts[0]=='items' and parts[2]=='segments':
            return 200,intake.ingest(parts[1],**body())
    raise FileNotFoundError('Unknown intake resource')


def dispatch_regional(p, method, tail, q, body):
    if method=='GET' and not q and tail in ('/status','/settings','/watches'):
        return 200,{'/status':p.status,'/settings':p.settings,'/watches':p.watches}[tail]()
    if method=='POST' and not q and tail in ('/settings','/watches'):
        return (201 if tail=='/watches' else 200), (p.create if tail=='/watches' else p.configure)(**body())
    if method=='GET' and tail=='/youtube-api-metadata' and set(q)<={'limit'}:
        return 200,p.api_metadata(**{k:int(v) for k,v in q.items()})
    if method=='GET' and tail=='/street-interviews' and set(q)<={'limit'}:
        return 200,p.street_interviews(**{k:int(v) for k,v in q.items()})
    if method=='GET' and tail in ('/episodes','/plans'):
        field='source_id' if tail=='/episodes' else 'watch_id'
        if set(q)<={field,'after','limit'}:
            return 200,(p.episodes if tail=='/episodes' else p.plans)(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    parts=tail.split('/')[1:]
    if method=='POST' and not q and len(parts)==3 and parts[0]=='watches':
        if parts[2]=='enable':
            return 200,p.enable(parts[1],**body())
        if parts[2]=='poll':
            if body(): raise ValueError('Poll takes an empty JSON object')
            return 200,p.poll(parts[1])
    raise FileNotFoundError('Unknown regional intake resource')


def dispatch_clips(clips,method,tail,q,body):
    if tail=='/settings' and not q:
        if method=='GET':return 200,clips.settings()
        if method=='POST':return 200,clips.configure(**body())
    if method=='GET' and not tail and set(q)<={'dialect','sample_id','after','limit'}:
        return 200,clips.list(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    if method=='GET' and tail=='/grants' and set(q)<={'speaker'}:
        return 200,clips.grants(**q)
    if method=='POST' and tail=='/grants' and not q:
        return 201,clips.grant(**body())
    if method=='POST' and tail=='/purge' and not q:
        if body(): raise ValueError('Purge takes an empty object')
        return 200,{'purged':clips.purge()}
    parts=tail.split('/')[1:]
    if not q:
        if method=='DELETE' and len(parts)==2 and parts[0]=='grants':
            return 200,clips.revoke(parts[1])
        if method=='DELETE' and len(parts)==1:
            return 200,clips.delete(parts[0])
        if method=='GET' and len(parts)==2 and parts[1]=='audio':
            return 200,clips.audio(parts[0])
        if method=='POST' and len(parts)==2 and parts[1]=='review':
            return 200,clips.review(parts[0],**body())
    raise FileNotFoundError('Unknown audio clip resource')
