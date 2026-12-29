"""Offline qualification of the bundled word-specific pronunciation probes.

Only a pinned local StemLab vocabulary and independently annotated, private
observation receipts are used. No capture, training or inference is started.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import unicodedata

from . import synthesis_qualification as q
from . import synthesis_linguistic_coverage as lc
from . import synthesis_phones
from . import synthesis_regional_targets as regional
from .synthesis_shared import normalize_word

SCHEMA='gobshite.pronunciation-qualification.v1'
CASES='gobshite.pronunciation-reference-cases.v1'
PASSAGE_CASES='gobshite.pronunciation-reference-cases.saa-passage.v2'
PASSAGE_BENCHMARK='saa-passage-v2'
MAX_BYTES=32*1024**2
MAX_CASES=512
MAX_PATHS=8
REFERENCES=('a','b','other','ambiguous')
OUTCOMES=('a','b','both','neither','unsupported','no-safe-word','no-phone-evidence')


def families():
    result={'foot-strut':('cut',('k','ʊ','t'),('k','ʌ','t'))}
    for family,_,_,pair in regional.CONTRASTS:
        a,b=(tokens for _,tokens in pair)
        if a[0]!=b[0]:
            raise ValueError('Contrast pair must share a word')
        result[family]=(a[0],a[1:],b[1:])
    return result


# Distinct benchmark identifiers: never pool alternative lexical items
# with the original exact-word results. GOAT/go is unchanged.
PASSAGE_FAMILIES={
    'saa-brother':('brother',('b','ɹ','ʊ','ð','ə'),('b','ɹ','ʌ','ð','ə')),
    'saa-ask':('ask',('a','s','k'),('ɑː','s','k')),
    'saa-snake':('snake',('s','n','eː','k'),('s','n','eɪ','k')),
    'goat':('go',('ɡ','oː'),('ɡ','əʊ')),
    'saa-store':('store',('s','t','ɔː','ɹ'),('s','t','ɔː')),
}


def surface(tokens):
    """Only equivalent Unicode and token boundaries, not phonetic aliases."""
    if (not isinstance(tokens,(list,tuple)) or not 1<=len(tokens)<=64
            or any(not isinstance(t,str) or not 1<=len(t)<=64 or t.startswith('<')
                   or any(c.isspace() or ord(c)<32 for c in t) for t in tokens)):
        return None
    return unicodedata.normalize('NFC',''.join(tokens))


def paths(sequence,labels,blank):
    """Enumerate a bounded set of exact-surface segmentations."""
    target=surface(sequence)
    if target is None or len(target)>64:
        raise ValueError('Invalid phone target surface')
    # NFD permits a combining mark to be a separate model token.
    target=unicodedata.normalize('NFD',target)
    usable=[(p,unicodedata.normalize('NFD',p)) for i,p in enumerate(labels)
            if i!=blank and surface([p]) is not None]
    usable.sort(key=lambda pair:(-len(pair[1]),pair[0]))
    results=[[] for _ in range(len(target)+1)]
    results[-1]=[()]
    for i in range(len(target)-1,-1,-1):
        for raw,piece in usable:
            if target.startswith(piece,i):
                for suffix in results[i+len(piece)]:
                    candidate=(raw,*suffix)
                    # Cross-token canonical ordering may differ from simple
                    # NFD concatenation: verify full Unicode surface too.
                    if len(candidate)<=64 and candidate not in results[i]:
                        results[i].append(candidate)
                    if len(results[i])>=MAX_PATHS:
                        break
            if len(results[i])>=MAX_PATHS:
                break
    return [list(p) for p in results[0] if surface(p)==surface(sequence)]


def audit(labels,blank,fingerprint,*,benchmark=None):
    q.sha(fingerprint)
    if (not isinstance(labels,(list,tuple)) or not 2<=len(labels)<=1024
            or any(not isinstance(p,str) or not 1<=len(p)<=64 for p in labels)
            or len(set(labels))!=len(labels) or type(blank) is not int
            or not 0<=blank<len(labels) or labels[blank]!='<pad>'):
        raise ValueError('Invalid pinned StemLab vocabulary')
    allowed=set(labels)-{labels[blank]}
    if benchmark not in (None,PASSAGE_BENCHMARK):
        raise ValueError('Unknown pronunciation benchmark')
    probes={}
    definitions=PASSAGE_FAMILIES if benchmark==PASSAGE_BENCHMARK else families()
    for name,(word,a,b) in definitions.items():
        variants={}
        for key,seq in (('a',a),('b',b)):
            direct=all(p in allowed and surface([p]) is not None for p in seq)
            alternatives=paths(seq,labels,blank)
            if direct and list(seq) not in alternatives:
                alternatives=[list(seq),*alternatives[:MAX_PATHS-1]]
            variants[key]={'tokens':list(seq),'exact_supported':direct,
                           'segmented_supported':bool(alternatives),
                           'example_tokenisations':alternatives}
        probes[name]={'word':word,'variants':variants,
                      'exact_pair_supported':all(v['exact_supported'] for v in variants.values()),
                      'segmented_pair_supported':all(v['segmented_supported'] for v in variants.values())}
    return {'model_fingerprint':fingerprint,'vocabulary_sha256':q.digest(list(labels)),
            'blank_index':blank,'probes':probes,
            'exact_supported_pairs':sum(v['exact_pair_supported'] for v in probes.values()),
            'segmented_supported_pairs':sum(v['segmented_pair_supported'] for v in probes.values())}


def overlapping_word(obs,word,start,end):
    """Find one safe ASR window with >= 50% overlap of both intervals.

    Independent annotation bounds need not exactly equal ASR bounds.
    Reject competing overlapping windows rather than choosing by label.
    """
    asr,diar=obs.get('asr'),obs.get('diarization')
    if not isinstance(asr,dict) or asr.get('flags')!=[] or not isinstance(diar,dict):
        return None
    rows,intervals=asr.get('words'),diar.get('intervals')
    if not isinstance(rows,list) or len(rows)>300 or not isinstance(intervals,list) or len(intervals)>8000:
        raise ValueError('Unbounded word or diarization evidence')
    possible=[]
    cursor=obs['start']
    for row in rows:
        a,b=row['start'],row['end']
        if type(a) is not int or type(b) is not int or not cursor<=a<b<=obs['end']:
            raise ValueError('Invalid ASR word clock')
        cursor=b
        overlap=max(0,min(b,end)-max(a,start))
        if 2*overlap>=end-start and 2*overlap>=b-a:
            possible.append(row)
    if len(possible)!=1:
        return None
    row=possible[0]
    if (not isinstance(row.get('text'),str) or len(row['text'])>128
            or normalize_word(row['text'])!=word or row.get('inside_core') is not True
            or row.get('touches_block_edge') is not False or not lc.finite(row.get('confidence'),.8,1)
            or lc.cluster(intervals,row['start'],row['end']) is None):
        return None
    return row['start'],row['end']


def sequence(obs,word,start,end,fingerprint,labels):
    bounds=overlapping_word(obs,word,start,end)
    if bounds is None:
        return 'no-safe-word',None
    phones=obs.get('phones')
    if not isinstance(phones,dict):
        return 'no-phone-evidence',None
    provenance=phones.get('provenance') or {}
    if (provenance.get('model_fingerprint')!=fingerprint
            or phones.get('native_pcm_sha256')!=obs['native_pcm_sha256']
            or phones.get('session')!=obs['session']
            or phones.get('native_start')!=obs['start'] or phones.get('native_end')!=obs['end']
            or phones.get('native_rate')!=obs['rate']
            or phones.get('analysis_wav_sha256')!=(obs.get('analysis') or {}).get('wav_sha256')):
        raise ValueError('Phone evidence is not bound to the selected model and source')
    rows=phones.get('words')
    if not isinstance(rows,list) or len(rows)>300:
        raise ValueError('Unbounded phone evidence')
    matches=[r for r in rows if (r['start'],r['end'])==bounds]
    if len(matches)>1:
        raise ValueError('Duplicate phone window')
    if not matches:
        return 'no-phone-evidence',None
    tokens=matches[0].get('greedy_phones')
    if not isinstance(tokens,list) or len(tokens)>1500:
        raise ValueError('Invalid greedy phone sequence')
    if not tokens or any(not isinstance(t,str) or t not in labels for t in tokens) or surface(tokens) is None:
        return 'no-phone-evidence',None
    return None,tokens


def prediction(probe,tokens,unknown,mode):
    if not probe[mode+'_pair_supported']:
        return 'unsupported'
    if unknown is not None:
        return unknown
    hits=[]
    for key,v in probe['variants'].items():
        same=(tokens==v['tokens'] if mode=='exact' else surface(tokens)==surface(v['tokens']))
        if same:
            hits.append(key)
    return 'both' if len(hits)>1 else hits[0] if hits else 'neither'


def evaluate(doc,labels,blank,fingerprint):
    benchmark=PASSAGE_BENCHMARK if isinstance(doc,dict) and doc.get('schema')==PASSAGE_CASES else None
    capability=audit(labels,blank,fingerprint,benchmark=benchmark)
    if (not isinstance(doc,dict) or set(doc)!={'schema','evidence_class','annotation_protocol_sha256',
            'model_fingerprint','vocabulary_sha256','cases'} or doc['schema'] not in (CASES,PASSAGE_CASES)
            or doc['evidence_class'] not in ('synthetic','independently-annotated-reported')
            or doc['model_fingerprint']!=fingerprint
            or doc['vocabulary_sha256']!=capability['vocabulary_sha256']):
        raise ValueError('Reference case manifest is not bound to this model vocabulary')
    q.sha(doc['annotation_protocol_sha256'])
    cases=doc['cases']
    if not isinstance(cases,list) or not 1<=len(cases)<=MAX_CASES:
        raise ValueError('Require bounded reference cases')
    matrices={name:{mode:{ref:dict.fromkeys(OUTCOMES,0) for ref in REFERENCES}
                    for mode in ('exact','segmented')} for name in capability['probes']}
    groups={name:set() for name in matrices}
    seen=set()
    labels=set(labels)-{labels[blank]}
    for case in cases:
        if set(case)!={'family','reference','source_group_sha256','annotation_sha256',
                       'start','end','observation','observation_sha256'}:
            raise ValueError('Invalid independently annotated case')
        family,reference=case['family'],case['reference']
        if family not in matrices or reference not in REFERENCES:
            raise ValueError('Unknown contrast family or reference label')
        group=q.sha(case['source_group_sha256'])
        q.sha(case['annotation_sha256'])
        obs=case['observation']
        pin=q.sha(case['observation_sha256'])
        if q.digest(obs)!=pin or obs.get('schema')!='gobshite.synthesis-acoustic-evidence.v1':
            raise ValueError('Observation digest/schema mismatch')
        q.sha(obs['native_pcm_sha256'])
        q.sha((obs.get('analysis') or {})['wav_sha256'])
        a,b=case['start'],case['end']
        if (type(a) is not int or type(b) is not int or not obs['start']<=a<b<=obs['end']
                or type(obs['rate']) is not int or not 24000<=obs['rate']<=96000):
            raise ValueError('Invalid annotation native interval')
        key=(obs['native_pcm_sha256'],a,b,family)
        if key in seen:
            raise ValueError('Duplicate annotated occurrence')
        seen.add(key)
        groups[family].add(group)
        probe=capability['probes'][family]
        unknown,tokens=sequence(obs,probe['word'],a,b,fingerprint,labels)
        for mode in ('exact','segmented'):
            outcome=prediction(probe,tokens,unknown,mode)
            matrices[family][mode][reference][outcome]+=1
    results={}
    for family,methods in matrices.items():
        result={'source_groups':len(groups[family]),'methods':{}}
        for mode,matrix in methods.items():
            n=sum(sum(matrix[ref].values()) for ref in REFERENCES)
            eligible=sum(sum(matrix[ref].values()) for ref in ('a','b'))
            correct=matrix['a']['a']+matrix['b']['b']
            predictions=sum(matrix[ref][label] for ref in REFERENCES for label in ('a','b'))
            result['methods'][mode]={'cases':n,'reference_a_or_b':eligible,'correct_a_or_b':correct,
                'positive_predictions':predictions,'a_or_b_recall_including_abstentions':correct/eligible if eligible else None,
                'positive_prediction_precision_on_nonambiguous_references':(
                    correct/(predictions-matrix['ambiguous']['a']-matrix['ambiguous']['b'])
                    if predictions>matrix['ambiguous']['a']+matrix['ambiguous']['b'] else None),
                'counts':matrix}
        results[family]=result
    return {'schema':SCHEMA,'benchmark':benchmark or 'original-word-v1','evidence_class':doc['evidence_class'],
            'annotation_protocol_sha256':doc['annotation_protocol_sha256'],
            'input_manifest_sha256':q.digest(doc),'vocabulary':capability,
            'families':results,'independent_annotation_verified':False,
            'heldout_independence_verified':False,'qualification_passed':False,
            'training_authorized':False}


def local_json(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path or not path.is_file():
        raise ValueError('Require canonical existing private reference file')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError('Reference file exceeds byte bound')
    return json.loads(raw)


def main():
    parser=argparse.ArgumentParser(description='Audit a pinned local phone checkpoint and optionally evaluate annotated receipts')
    parser.add_argument('--model',required=True,type=Path)
    parser.add_argument('--model-sha256',required=True)
    parser.add_argument('--cases',type=Path)
    parser.add_argument('--benchmark',choices=(PASSAGE_BENCHMARK,))
    args=parser.parse_args()
    api=synthesis_phones._api()
    fingerprint=q.sha(args.model_sha256)
    if api.snapshot(args.model)!=fingerprint:
        raise ValueError('Phone snapshot differs from expected fingerprint')
    labels,blank=api.vocabulary(args.model)
    if api.snapshot(args.model)!=fingerprint:
        raise ValueError('Phone snapshot changed during audit')
    if args.cases:
        doc=local_json(args.cases)
        if args.benchmark and doc.get('schema')!=PASSAGE_CASES:
            raise ValueError('Cases do not match requested benchmark')
        result=evaluate(doc,labels,blank,fingerprint)
    else:
        result={'schema':SCHEMA,'benchmark':args.benchmark or 'original-word-v1',
                'vocabulary':audit(labels,blank,fingerprint,benchmark=args.benchmark),
                'qualification_passed':False,'training_authorized':False}
    print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
