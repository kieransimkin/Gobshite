"""Source-bound pronunciation hypotheses from StemLab, not training labels."""
from __future__ import annotations

import re

from .synthesis_audio import ANALYSIS_RATE, Block, activity

SCHEMA = 'gobshite.synthesis-phones.v1'
HEX = re.compile(r'[0-9a-f]{64}')


def _api():
    try:
        from stemlab import speech_phones
    except ImportError as exc:
        raise ImportError('Install a released StemLab with speech-phones support') from exc
    if speech_phones.PROTOCOL != 'stemlab-speech-phones-v1':
        raise RuntimeError('Unsupported StemLab phone evidence protocol')
    return speech_phones


def PhoneProvider(*args, progress=None, **kwargs):
    with activity('Loading pinned local StemLab phoneme model', progress):
        return _api().PhoneCTC(*args, **kwargs)


def requests(block, words, analysis_frames):
    """Map native supplied word windows inward to complete analysis samples."""
    if (not isinstance(block, Block) or type(analysis_frames) is not int
            or analysis_frames <= 0 or abs(analysis_frames * block.rate - block.frames * ANALYSIS_RATE) > block.rate
            or not isinstance(words, list) or not 1 <= len(words) <= 300):
        raise ValueError('Invalid bound phone word evidence')
    out = []
    previous = block.start
    for row in words:
        if not isinstance(row, dict) or set(row) != {'start', 'end', 'variants'}:
            raise ValueError('Supply native word bounds and explicit variants')
        a,b = row['start'],row['end']
        if type(a) is not int or type(b) is not int or not previous <= a < b <= block.end:
            raise ValueError('Invalid ordered native word bounds')
        previous = b
        lo = -(-((a-block.start)*ANALYSIS_RATE)//block.rate)
        hi = min(analysis_frames,(b-block.start)*ANALYSIS_RATE//block.rate)
        if lo >= hi:
            raise ValueError('Word has no complete analysis sample')
        out.append({'start':lo,'end':hi,'variants':row['variants']})
    return out


def evidence(block, words, rows, analysis_frames, provenance, digest):
    """Bind hypotheses to the original source; no claims of independent alignment."""
    if not isinstance(digest,str) or not HEX.fullmatch(digest):
        raise ValueError('Invalid analysis WAV hash')
    api = _api()
    provenance = api.validate_provenance(provenance)
    expected = requests(block, words, analysis_frames)
    if not isinstance(rows,list) or len(rows)!=len(expected):
        raise ValueError('Phone result does not cover requested word windows')
    import math
    result=[]
    for original,request,row in zip(words,expected,rows):
        if (not isinstance(row,dict) or row.get('start')!=request['start'] or row.get('end')!=request['end']
                or row.get('status') not in ('unknown','compared')
                or not isinstance(row.get('greedy_phones'),list) or len(row['greedy_phones'])>1500
                or any(not isinstance(p,str) or not p or len(p)>64 for p in row['greedy_phones'])
                or not isinstance(row.get('variants'),list) or len(row['variants'])>12):
            raise ValueError('Invalid word hypothesis receipt')
        allowed={tuple(v) for v in request['variants']}
        found=set()
        variants=[]
        for v in row['variants']:
            if not isinstance(v,dict) or not isinstance(v.get('phones'),list):
                raise ValueError('Invalid pronunciation result')
            phones=tuple(v['phones'])
            if phones not in allowed or phones in found or v.get('status') not in ('compared','unsupported','insufficient-frames'):
                raise ValueError('Unexpected pronunciation hypothesis')
            found.add(phones)
            item={'phones':list(phones),'status':v['status']}
            if v['status']=='compared':
                score=v.get('mean_path_log_probability')
                intervals=v.get('intervals')
                if (type(score) not in (int,float) or not math.isfinite(score) or score>0
                        or not isinstance(intervals,list) or len(intervals)!=len(phones)):
                    raise ValueError('Invalid pronunciation path score or intervals')
                cursor=request['start']
                native=[]
                for phone,interval in zip(phones,intervals):
                    a,b=interval['start'],interval['end']
                    if (interval['phone']!=phone or type(a) is not int or type(b) is not int
                            or not cursor<=a<b<=request['end']):
                        raise ValueError('Invalid phone interval')
                    cursor=b
                    first=block.start+a*block.rate//ANALYSIS_RATE
                    last=block.start+b*block.rate//ANALYSIS_RATE
                    if not original['start']<=first<last<=original['end']:
                        raise ValueError('Mapped phone outside supplied native word')
                    native.append({'phone':phone,'start':first,'end':last})
                item.update(mean_path_log_probability=score,intervals=native)
            variants.append(item)
        scored=sorted((v for v in variants if v['status']=='compared'),key=lambda v:(-v['mean_path_log_probability'],v['phones']))
        if bool(scored)!=(row['status']=='compared'):
            raise ValueError('Inconsistent pronunciation comparison status')
        if scored and (found!=allowed or row.get('best_hypothesis')!=scored[0]['phones']):
            raise ValueError('Incomplete or inconsistent pronunciation comparison')
        result.append({'start':original['start'],'end':original['end'],'status':row['status'],
                       'greedy_phones':list(row['greedy_phones']),'variants':variants,
                       'best_hypothesis':scored[0]['phones'] if scored else None,
                       'margin':(scored[0]['mean_path_log_probability']-scored[1]['mean_path_log_probability']) if len(scored)>1 else None})
    return {'schema':SCHEMA,'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'native_rate':block.rate,
            'analysis_wav_sha256':digest,'analysis_frames':analysis_frames,'provenance':provenance,
            'words':result,'pronunciation_verified':False,'independent_alignment_verified':False,
            'training_eligible':False}
