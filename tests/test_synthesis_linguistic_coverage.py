import copy
import json
import sqlite3
import time

import pytest

from gobshite import synthesis_linguistic_coverage as lc
from gobshite import synthesis_qualification as q

R = 24000
PIN = 'a'*64
GRANT = 'b'*64
PCM = 'c'*64
WAV = 'd'*64
TARGETS = {'phrase-a':{'kind':'phrase','tokens':['how','ay'],'min_clips':3},
           'phone-a':{'kind':'phones','tokens':['a','ɪ'],'min_clips':2},
           'rise-a':{'kind':'pitch-rise','tokens':[],'min_clips':1},
           'fall-a':{'kind':'pitch-fall','tokens':[],'min_clips':1}}


def fixture():
    shared = {'session':'epoch','native_pcm_sha256':PCM,'native_start':0,'native_end':3*R,
              'analysis_wav_sha256':WAV}
    words = [{'start':R,'end':R+R//2,'text':'How','inside_core':True,
              'touches_block_edge':False,'confidence':.95},
             {'start':R+R//2,'end':2*R,'text':'ay!','inside_core':True,
              'touches_block_edge':False,'confidence':.95}]
    return {'schema':'gobshite.synthesis-acoustic-evidence.v1','session':'epoch','rate':R,'channels':1,
            'start':0,'end':3*R,'core_start':0,'core_end':3*R,'native_pcm_sha256':PCM,
            'training_eligible':False,'analysis':{'wav_sha256':WAV},
            'asr':{**shared,'flags':[],'words':words},
            'diarization':{**shared,'intervals':[{'start':0,'end':3*R,'speakers':['speaker-0000'],
                          'activity':'single-cluster-detected'}]},
            'phones':{**shared,'words':[{'start':R+R//2,'end':2*R,'greedy_phones':['a','ɪ']}]},
            'pitch':{'provenance':{'crop_sha256':WAV},'frames':[
                {'frame':R+i*R//50,'confidence':.95,'f0_hz':100+4*i} for i in range(25)]}}


def test_provisional_targets_and_pitch():
    assert lc.targets({'north':TARGETS},['north']) == {'north':TARGETS}
    assert lc.features(fixture(),TARGETS)=={'phrase-a','phone-a','rise-a'}
    obs=fixture()
    obs['pitch']['frames'].reverse()
    assert lc.features(obs,TARGETS)=={'phrase-a','phone-a'}
    obs['asr']['flags']=['decoder-repetition']
    assert lc.features(obs,TARGETS)==set()


def test_unsafe_words_overlap_and_cross_word_phones():
    obs=fixture()
    obs['asr']['words'][1]['confidence']=.7
    assert lc.features(obs,TARGETS)=={'rise-a'}
    obs=fixture()
    obs['diarization']['intervals']=[{'start':0,'end':R+R//2,'speakers':['a'],'activity':'single-cluster-detected'},
        {'start':R+R//2,'end':3*R,'speakers':['b'],'activity':'single-cluster-detected'}]
    assert lc.features(obs,TARGETS)=={'phone-a','rise-a'}
    obs['diarization']['intervals'][1]['activity']='overlap-detected'
    assert lc.features(obs,TARGETS)=={'rise-a'}
    obs=fixture()
    obs['phones']['words']=[{'start':R,'end':R+R//2,'greedy_phones':['a']},
                           {'start':R+R//2,'end':2*R,'greedy_phones':['ɪ']}]
    assert lc.features(obs,TARGETS)=={'phrase-a','rise-a'}


def test_reject_invalid_targets():
    with pytest.raises(ValueError): lc.targets({'unknown':TARGETS},['north'])
    with pytest.raises(ValueError): lc.targets({'north':{'x':{'kind':'phrase','tokens':['How'],'min_clips':3}}},['north'])
    with pytest.raises(ValueError): lc.targets({'north':{'x':{'kind':'pitch-rise','tokens':['x'],'min_clips':3}}},['north'])


def populate(db, expiry=None):
    db.execute('CREATE TABLE clips(id TEXT, body TEXT, pcm BLOB, expires REAL)')
    db.execute('CREATE TABLE analyses(clip_id TEXT, pin TEXT, body TEXT, sha256 TEXT)')
    expiry = expiry or time.time()+100
    rec={'source':{'session':'epoch','rate':R,'channels':1},'start':0,'end':3*R,'pcm_sha256':PCM,
         'collection_permission_sha256':GRANT,'training_eligible':False}
    key=q.digest(rec)
    receipt={'schema':'gobshite.synthesis-discovery-analysis.v1','discovery_id':key,
             'analysis_policy_sha256':PIN,'collection_permission_sha256':GRANT,'expires_epoch':expiry,
             'observation':fixture(),'training_authorized':False}
    db.execute('INSERT INTO clips VALUES(?,?,?,?)',(key,json.dumps(rec),bytes(6*R),expiry))
    db.execute('INSERT INTO analyses VALUES(?,?,?,?)',(key,PIN,json.dumps(receipt),q.digest(receipt)))


def test_scan_metadata_bindings_and_budget(monkeypatch):
    with sqlite3.connect(':memory:') as db:
        populate(db)
        result=lc.scan(db,TARGETS,PIN,GRANT)
        assert result=={'scanned_clips':1,'truncated':False,'hits':{'phrase-a':1,'phone-a':1,'rise-a':1,'fall-a':0}}
        monkeypatch.setattr(lc,'MAX_BYTES',1)
        assert lc.scan(db,TARGETS,PIN,GRANT)['truncated']
    with sqlite3.connect(':memory:') as db:
        populate(db)
        monkeypatch.setattr(lc,'MAX_BYTES',8*1024**2)
        db.execute("UPDATE analyses SET sha256='changed'")
        with pytest.raises(ValueError,match='binding'): lc.scan(db,TARGETS,PIN,GRANT)
    with sqlite3.connect(':memory:') as db:
        populate(db,time.time()-1)
        assert lc.scan(db,TARGETS,PIN,GRANT)['scanned_clips']==0


def test_asr_apostrophe_variants_match_same_target():
    obs=fixture()
    obs['asr']['words'][0]['text']='Butcher’s'
    obs['asr']['words'][1]['text']='hook'
    target={'x':{'kind':'phrase','tokens':["butcher's",'hook'],'min_clips':2}}
    assert lc.features(obs,target)=={'x'}
    target['x']['tokens'][0]='butcher’s'
    assert lc.features(obs,target)=={'x'}


def test_word_bound_phones_require_the_matching_safe_word():
    obs=fixture()
    target={'cut-foot':{'kind':'word-phones','tokens':['cut','ʊ'],'min_clips':2},
            'cut-strut':{'kind':'word-phones','tokens':['cut','ʌ'],'min_clips':2}}
    assert lc.targets({'north':target},['north'])=={'north':target}
    obs['phones']['words'][0]['greedy_phones']=['k','ʊ','t']
    assert not lc.features(obs,target)
    obs['asr']['words'][1]['text']='cut'
    assert lc.features(obs,target)=={'cut-foot'}
    obs['phones']['words'][0]['greedy_phones']=['k','ʌ','t']
    assert lc.features(obs,target)=={'cut-strut'}
    obs['asr']['words'][1]['confidence']=.7
    assert not lc.features(obs,target)


def test_exact_word_phone_contrasts_do_not_match_subsequences():
    obs=fixture()
    obs['asr']['words'][1]['text']='hard'
    target={'r-token':{'kind':'word-phones-exact','tokens':['hard','h','ɑː','ɹ','d'],'min_clips':2},
            'no-r-token':{'kind':'word-phones-exact','tokens':['hard','h','ɑː','d'],'min_clips':2}}
    assert lc.targets({'north':target},['north'])=={'north':target}
    row=obs['phones']['words'][0]
    row['greedy_phones']=['h','ɑː','ɹ','d']
    assert lc.features(obs,target)=={'r-token'}
    row['greedy_phones']=['h','ɑː','d']
    assert lc.features(obs,target)=={'no-r-token'}
    for seq in ([], ['h','ɑː'], ['ɑː','d'], ['h','ɑː','ɹ','d','s']):
        row['greedy_phones']=seq
        assert lc.features(obs,target)==set()
    row['greedy_phones']=['h','ɑː','d']
    obs['asr']['words'][1]['text']='heart'
    assert lc.features(obs,target)==set()
    obs['asr']['words'][1]['text']='hard'
    obs['asr']['words'][1]['confidence']=.7
    assert lc.features(obs,target)==set()


def test_exact_word_probe_rejects_missing_phone_sequence():
    with pytest.raises(ValueError):
        lc.targets({'north':{'invalid':{'kind':'word-phones-exact','tokens':['hard'],'min_clips':2}}},['north'])


def test_opportunities_require_safe_word_and_remain_separate_in_scan():
    entries={'variant-a':{'kind':'word-phones-exact','tokens':['ay','a','e'],'min_clips':2},
             'variant-b':{'kind':'word-phones-exact','tokens':['ay','e'],'min_clips':2}}
    obs=fixture()
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{
        'variant-a':'unmatched-phone-sequence','variant-b':'unmatched-phone-sequence'})
    obs['phones']=None
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{
        'variant-a':'missing-phone-sequence','variant-b':'missing-phone-sequence'})
    obs['asr']['words'][1]['confidence']=.7
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{})
    obs=fixture()
    obs['asr']['flags']=['decoder-repetition']
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{})
    with sqlite3.connect(':memory:') as db:
        populate(db)
        report=lc.scan(db,entries,PIN,GRANT,include_candidates=True)
    assert report['hits']=={'variant-a':0,'variant-b':0}
    assert report['phonetic_opportunities']=={'variant-a':1,'variant-b':1}
    candidate,=report['candidates']
    assert candidate['target_hits']==[]
    assert candidate['phonetic_opportunities']=={
        'variant-a':'unmatched-phone-sequence','variant-b':'unmatched-phone-sequence'}


def test_partial_pitch_opportunity_separate_from_matches(monkeypatch):
    entries={k:TARGETS[k] for k in ('rise-a','fall-a')}
    obs=fixture()
    obs['pitch']['frames']=obs['pitch']['frames'][:12]
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{
        'rise-a':'incomplete-pitch-contour','fall-a':'incomplete-pitch-contour'})
    obs['asr']['words'][0]['confidence']=.7
    assert lc.features(obs,entries,include_opportunities=True)==(set(),{})
    with sqlite3.connect(':memory:') as db:
        populate(db)
        raw=db.execute('SELECT body FROM analyses').fetchone()[0]
        receipt=json.loads(raw)
        receipt['observation']['pitch']['frames']=receipt['observation']['pitch']['frames'][:12]
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        report=lc.scan(db,entries,PIN,GRANT,include_candidates=True)
    assert report['hits']=={'rise-a':0,'fall-a':0}
    assert report['prosodic_opportunities']=={'rise-a':1,'fall-a':1}
    candidate,=report['candidates']
    assert not candidate['target_hits'] and 'phonetic_opportunities' not in candidate
    assert candidate['prosodic_opportunities']=={
        'rise-a':'incomplete-pitch-contour','fall-a':'incomplete-pitch-contour'}


def test_word_timing_is_separate_from_target_matches():
    from test_synthesis_word_timing import fixture as timing_fixture
    with sqlite3.connect(':memory:') as db:
        populate(db)
        receipt=json.loads(db.execute('SELECT body FROM analyses').fetchone()[0])
        obs=receipt['observation']
        obs['asr']['words']=timing_fixture()['asr']['words']
        obs['phones']=None
        obs['pitch']=None
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        report=lc.scan(db,TARGETS,PIN,GRANT,include_candidates=True)
    assert all(n==0 for n in report['hits'].values())
    assert report['word_timing_coverage']=={
        'aligned-word-rate':{'medium':1},'inter-word-gap-share':{'medium':1},
        'word-duration-variation':{'low':1}}
    candidate,=report['candidates']
    assert candidate['word_timing']['words']==5
    assert candidate['target_hits']==[]


def test_vowel_occupancy_scan_preserves_receipt_binding_and_target_counts():
    from test_synthesis_vowel_occupancy import fixture as occupancy_fixture
    with sqlite3.connect(':memory:') as db:
        populate(db)
        receipt=json.loads(db.execute('SELECT body FROM analyses').fetchone()[0])
        obs=receipt['observation']
        synthetic=occupancy_fixture()
        obs['asr']['words']=synthetic['asr']['words']
        obs['diarization']['intervals']=[{'start':0,'end':3*R,
            'activity':'single-cluster-detected','speakers':['anonymous']}]
        obs['phones']={**obs['phones'],**synthetic['phones']}
        obs['pitch']=None
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        report=lc.scan(db,{},PIN,GRANT,include_candidates=True)
    assert report['hits']=={}
    assert report['vowel_occupancy_coverage']=={
        'vowel-occupancy-ms':{'medium':1},'vowel-occupancy-share':{'low':1}}
    candidate,=report['candidates']
    assert candidate['vowel_occupancy']['words']==3 and candidate['target_hits']==[]


def test_vowel_occupancy_scan_uses_pinned_receipt_and_preserves_hits():
    from test_synthesis_vowel_occupancy import fixture as vowel_fixture
    with sqlite3.connect(':memory:') as db:
        populate(db)
        receipt=json.loads(db.execute('SELECT body FROM analyses').fetchone()[0])
        obs=receipt['observation']
        v=vowel_fixture()
        obs['asr']['words']=v['asr']['words']
        obs['phones'].update(v['phones'])
        obs['pitch']=None
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        report=lc.scan(db,TARGETS,PIN,GRANT,include_candidates=True)
    assert all(n==0 for n in report['hits'].values())
    assert report['vowel_occupancy_coverage']=={
        'vowel-occupancy-ms':{'medium':1},'vowel-occupancy-share':{'low':1}}
    candidate,=report['candidates']
    assert candidate['vowel_occupancy']['median_occupancy_ms']==80
    assert candidate['target_hits']==[]


def test_relative_vowel_cues_require_pinned_complete_pitch_and_preserve_hits():
    from test_synthesis_vowel_occupancy import fixture as vowel_fixture
    with sqlite3.connect(':memory:') as db:
        populate(db)
        receipt=json.loads(db.execute('SELECT body FROM analyses').fetchone()[0])
        obs=receipt['observation']
        v=vowel_fixture()
        obs['asr']['words']=v['asr']['words']
        obs['phones'].update(v['phones'])
        frames=[]
        for i,word in enumerate(obs['phones']['words']):
            interval=word['variants'][0]['intervals'][1]
            if i==2:
                interval['end']+=80*R//1000
            for pos in range(interval['start'],interval['end'],16*R//1000):
                frames.append({'frame':pos,'confidence':.95,'f0_hz':130 if i==2 else 100,
                               'loudness_db':-24 if i==2 else -30})
        obs['pitch']['frames']=frames
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        report=lc.scan(db,TARGETS,PIN,GRANT,include_candidates=True)
        candidate,=report['candidates']
        assert candidate['relative_vowel_cues']['cue_counts']==[2,0,0,0,0,0,0,1]
        assert report['relative_vowel_cue_coverage']['words']==3
        assert report['relative_vowel_cue_coverage']['measured_clips']==1
        assert not candidate['target_hits']
        obs['pitch']['provenance']['crop_sha256']='f'*64
        db.execute('UPDATE analyses SET body=?,sha256=?',(json.dumps(receipt),q.digest(receipt)))
        with pytest.raises(ValueError,match='pitch provenance'):
            lc.scan(db,TARGETS,PIN,GRANT)
