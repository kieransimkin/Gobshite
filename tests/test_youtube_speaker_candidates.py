"""Synthetic native-frame candidate selection, without model inference."""
import hashlib
from types import SimpleNamespace
import pytest
from gobshite import youtube_speaker_candidates as c
from gobshite import youtube_audio as audio
from gobshite import street_interviews as street

R=24000
PIN='a'*64


def scenario():
    pcm=bytes([17,2])*R*20
    block=SimpleNamespace(rate=R,channels=1,core_start=0,core_end=20*R,
                          pcm_sha256=hashlib.sha256(pcm).hexdigest(),slice=lambda a,b:pcm[a*2:b*2])
    words=[];intervals=[];turns=[]
    for i,(speaker,text) in enumerate([('guest',"I'm from Leeds"),('host','Tell us your story'),('guest','ordinary conversation continues'),('other','another ordinary turn')]):
        a=i*4*R+7;b=a+3*R+5
        tokens=text.split()
        for j,t in enumerate(tokens):
            words.append(dict(start=a+(b-a)*j//len(tokens),end=a+(b-a)*(j+1)//len(tokens),text=t,confidence=.95,inside_core=True,touches_block_edge=False))
        intervals.append(dict(start=a,end=b,activity='single-cluster-detected',speakers=[speaker]))
        turns.append(dict(cluster=speaker,start_ms=a*1000//R,end_ms=b*1000//R,text=text))
    obs={'asr':{'flags':[],'words':words},'diarization':{'intervals':intervals}}
    def claim(speaker,kind,place,turn):
        return dict(cluster=speaker,claim_kind=kind,place=place,utterance_ms=[turn['start_ms'],turn['end_ms']])
    def entry(ts,cs):
        inv={'receipt_sha256':PIN,'turns':ts}
        report={'receipt_sha256':PIN,'turns_sha256':audio.digest(inv),'accent_verified':False,'training_authorized':False,'speaker_origin_leads':cs}
        return {'inventory':inv,'report':report}
    return block,obs,turns,claim,entry


def test_ordinary_first_exact_frames():
    block,obs,ts,claim,entry=scenario()
    e=entry(ts,[claim('guest',street.ORIGIN,'Leeds',ts[0])])
    rows=c.propose(block,obs,[e],receipt_pin=PIN)['rows']
    assert [r['native_frames'] for r in rows]==[[8*R+7,11*R+12],[7,3*R+12]]
    assert rows[0]['pcm_sha256']==hashlib.sha256(block.slice(8*R+7,11*R+12)).hexdigest()
    assert not rows[0]['acoustic_qualified'] and not rows[0]['training_authorized']
    assert not rows[0]['contains_origin_claim'] and rows[1]['contains_origin_claim']


def test_different_chain_not_linked():
    block,obs,ts,claim,entry=scenario()
    rows=c.propose(block,obs,[entry(ts[:2],[claim('guest',street.ORIGIN,'Leeds',ts[0])]),entry(ts[2:],[])],receipt_pin=PIN)['rows']
    assert len(rows)==1 and rows[0]['native_frames'][0]==7


@pytest.mark.parametrize('kind',['overlap','gap','other-speaker','confidence','ambiguous-ms','too-short','text'])
def test_unsafe_range(kind):
    block,obs,ts,claim,entry=scenario()
    a,b=obs['diarization']['intervals'][2]['start'],obs['diarization']['intervals'][2]['end']
    mid=(a+b)//2
    if kind in ('overlap','gap','other-speaker'):
        intervals=obs['diarization']['intervals']; row=intervals[2]
        between={'start':mid,'end':mid+10,'activity':'overlap-detected' if kind=='overlap' else 'single-cluster-detected','speakers':['other']}
        intervals[2:3]=[{**row,'end':mid}]+([] if kind=='gap' else [between])+[{**row,'start':mid+10}]
    elif kind=='confidence': obs['asr']['words'][-4]['confidence']=.5
    elif kind=='ambiguous-ms': obs['asr']['words'].append({**next(w for w in obs['asr']['words'] if w['start']==a),'start':a+1})
    elif kind=='too-short': block.core_end=b-1
    else: ts[2]['text']='incorrect text'
    assert c.native_range(block,obs,ts[2]) is None


def test_conflict_rank_and_residence():
    block,obs,ts,claim,entry=scenario()
    e=entry(ts,[claim('guest',street.ORIGIN,'Leeds',ts[0]),claim('guest',street.UPBRINGING,'Hull',ts[0]),claim('other',street.RESIDENCE,'Manchester',ts[3])])
    rows=c.propose(block,obs,[e],receipt_pin=PIN)['rows']
    assert rows[0]['cluster']=='other' and rows[0]['evidence_priority']==2
    assert all(r['multiple_strongest_places'] for r in rows[1:])


def test_changed_evidence_and_flag():
    block,obs,ts,claim,entry=scenario()
    e=entry(ts,[claim('guest',street.ORIGIN,'Leeds',ts[0])]);e['inventory']['turns'][0]['text']='changed'
    with pytest.raises(ValueError): c.propose(block,obs,[e],receipt_pin=PIN)
    obs['asr']['flags']=['unsafe']
    assert c.propose(block,obs,[e],receipt_pin=PIN)['rows']==[]
