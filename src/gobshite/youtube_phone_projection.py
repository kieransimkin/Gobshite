"""Bounded browser projection of original StemLab hypotheses, never human labels."""
from . import synthesis_phones

MAX_WORDS = 300
MAX_VARIANTS = 12
MAX_VARIANT_PHONES = 1500


def project(block, observation, index):
    """List native word windows or inspect one word, without exposing provenance paths."""
    if index is not None and (type(index) is not int or not 0 <= index < MAX_WORDS):
        raise ValueError('Invalid hypothesis index')
    report = observation.get('phones')
    if report is None:
        if index is not None:
            raise ValueError('No phone hypothesis')
        return {'status':'unavailable','words':[], 'training_authorized':False}
    if (not isinstance(report, dict) or report.get('schema') != synthesis_phones.SCHEMA
            or report.get('session') != block.session
            or report.get('native_pcm_sha256') != block.pcm_sha256
            or report.get('native_start') != block.start or report.get('native_end') != block.end
            or report.get('native_rate') != block.rate
            or report.get('training_eligible') is not False
            or report.get('pronunciation_verified') is not False
            or report.get('independent_alignment_verified') is not False):
        raise ValueError('Phone hypotheses differ from native evidence')
    rows = report.get('words')
    if not isinstance(rows, list) or len(rows) > MAX_WORDS:
        raise ValueError('Unbounded phone hypotheses')
    windows = []
    previous = block.start
    for i, row in enumerate(rows):
        a,b = row['start'],row['end']
        if (type(a) is not int or type(b) is not int or not previous <= a < b <= block.end
                or row['status'] not in ('compared','unknown')):
            raise ValueError('Invalid hypothesis window')
        windows.append({'word_index':i,'start':a-block.start,'end':b-block.start,'status':row['status']})
        previous = b
    if index is None:
        return {'status':'hypotheses','words':windows,'training_authorized':False}
    if index >= len(rows):
        raise ValueError('Unknown hypothesis word')
    row = rows[index]
    variants = row['variants']
    if not isinstance(variants,list) or len(variants)>MAX_VARIANTS:
        raise ValueError('Unbounded pronunciation variants')
    result=[]
    for variant in variants:
        phones=variant['phones']
        status=variant['status']
        if (not isinstance(phones,list) or not 1<=len(phones)<=MAX_VARIANT_PHONES
                or any(not isinstance(p,str) or not p or len(p)>64 for p in phones)
                or status not in ('compared','unsupported','insufficient-frames')):
            raise ValueError('Invalid pronunciation variant')
        projected=[]
        if status=='compared':
            intervals=variant['intervals']
            if not isinstance(intervals,list) or len(intervals)!=len(phones):
                raise ValueError('Invalid hypothesis alignment')
            cursor=row['start']
            for phone, interval in zip(phones,intervals):
                a,b=interval['start'],interval['end']
                if (interval['phone']!=phone or type(a) is not int or type(b) is not int
                        or not cursor<=a<b<=row['end']):
                    raise ValueError('Hypothesis outside word window')
                projected.append({'phone':phone,'start':a-block.start,'end':b-block.start})
                cursor=b
        result.append({'phones':phones,'status':status,'intervals':projected})
    return {'status':'hypotheses','word':windows[index],'variants':result,'training_authorized':False}
