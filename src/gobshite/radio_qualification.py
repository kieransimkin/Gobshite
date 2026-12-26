"""Held-out local acoustic qualification. No automatic speaker identification."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import AcousticScorer, read_json, load_config, PROTOCOL

SCHEMA='gobshite.radio-qualification.v1'
LABELS=('target','other-accent','non-speech')
MIN_CASES=30
MIN_GROUPS=10
HEX=re.compile(r'[0-9a-f]{64}')


def thresholds(speech,accent):
    for v in (speech,accent):
        if type(v) not in (float,int) or not math.isfinite(v) or not 0<v<=1:
            raise ValueError('Invalid retention threshold')
    return {'speech':speech,'accent':accent}


def manifest_rows(path,dialect):
    path=Path(path).resolve(strict=True)
    obj=read_json(path,limit=4*1024*1024)
    if (set(obj)!={'schema','dialect','independence_evidence','cases'} or
            obj['schema']!='gobshite.radio-eval-manifest.v1' or obj['dialect']!=dialect or
            not isinstance(obj['independence_evidence'],str) or
            not 20<=len(obj['independence_evidence'].strip())<=2000 or
            not isinstance(obj['cases'],list) or not 1<=len(obj['cases'])<=2000):
        raise ValueError('Require a reviewed independent acoustic evaluation manifest')
    seen=set()
    rows=[]
    group_labels={}
    for r in obj['cases']:
        if not isinstance(r,dict) or set(r)!={'audio','sha256','label','group','rights_evidence'}:
            raise ValueError('Invalid evaluation case')
        if (r['label'] not in LABELS or not isinstance(r['group'],str) or
                not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}',r['group']) or
                not isinstance(r['sha256'],str) or not HEX.fullmatch(r['sha256']) or
                not isinstance(r['rights_evidence'],str) or not 10<=len(r['rights_evidence'].strip())<=2000 or
                not isinstance(r['audio'],str)):
            raise ValueError('Require reviewed labels, source groups and evaluation permission')
        audio=(path.parent/r['audio']).resolve(strict=True)
        if Path(r['audio']).is_absolute() or not audio.is_relative_to(path.parent) or not audio.is_file():
            raise ValueError('Evaluation WAV must be inside the manifest directory')
        if file_hash(audio)!=r['sha256'] or r['sha256'] in seen:
            raise ValueError('Changed or duplicate evaluation audio')
        seen.add(r['sha256'])
        previous=group_labels.setdefault(r['group'],r['label'])
        if previous!=r['label']:
            raise ValueError('Use disjoint evaluation groups for each label')
        rows.append((audio,r))
    coverage(rows)
    return rows, file_hash(path)


def coverage(rows):
    counts=Counter()
    groups=defaultdict(set)
    for _,r in rows:
        counts[r['label']]+=1
        groups[r['label']].add(r['group'])
    if any(counts[k]<MIN_CASES or len(groups[k])<MIN_GROUPS for k in LABELS):
        raise ValueError('Need at least 30 windows and 10 independent groups per label')
    return counts,groups


def evaluate(outcomes,limits):
    """Recompute metrics; each independent group must also meet a recall/FPR gate."""
    counts=Counter()
    accepted=Counter()
    groups=defaultdict(Counter)
    seen=set()
    owners={}
    for r in outcomes:
        if (not isinstance(r,dict) or set(r)!={'sha256','label','group','speech_score','accent_score'}
                or r['label'] not in LABELS or not isinstance(r['group'],str) or not re.fullmatch(r'[0-9a-f]{64}',r['group'])
                or not isinstance(r['sha256'],str) or not HEX.fullmatch(r['sha256']) or r['sha256'] in seen):
            raise ValueError('Invalid qualification outcome')
        seen.add(r['sha256'])
        if owners.setdefault(r['group'],r['label'])!=r['label']:
            raise ValueError('Evaluation groups must be disjoint across labels')
        for key in ('speech_score','accent_score'):
            v=r[key]
            if type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1:
                raise ValueError('Invalid qualification score')
        label=r['label']
        selected=r['speech_score']>=limits['speech'] and r['accent_score']>=limits['accent']
        counts[label]+=1
        accepted[label]+=int(selected)
        groups[(label,r['group'])]['n']+=1
        groups[(label,r['group'])]['selected']+=int(selected)
    n_groups=Counter(k[0] for k in groups)
    if any(counts[k]<MIN_CASES or n_groups[k]<MIN_GROUPS for k in LABELS):
        raise ValueError('Incomplete evaluation coverage')
    tp=accepted['target']
    total=sum(accepted.values())
    precision=tp/total if total else 0.
    recall=tp/counts['target']
    other=accepted['other-accent']/counts['other-accent']
    non=accepted['non-speech']/counts['non-speech']
    balanced={label:sum(v['selected']/v['n'] for (k,_),v in groups.items() if k==label)/n_groups[label]
              for label in LABELS}
    passed=(precision>=.9 and recall>=.6 and other<=.05 and non<=.05 and
            balanced['target']>=.6 and balanced['other-accent']<=.05 and balanced['non-speech']<=.05)
    return {'counts':dict(counts),'groups':dict(n_groups),'accepted':{k:accepted[k] for k in LABELS},
            'precision':precision,'recall':recall,'other_accent_false_accept_rate':other,
            'non_speech_false_accept_rate':non,'group_balanced_accept_rates':balanced,
            'passes':passed}


def runtime(scorer):
    import transformers
    from stemlab import __version__ as stemlab_version
    return {'device':scorer.device,'torch':str(scorer.torch.__version__),
            'transformers':transformers.__version__,'stemlab':stemlab_version}


def local_training_receipt(config, rows):
    """Bind Gobshite-trained checkpoints to their input audit, if applicable."""
    accent=config['accent']
    if accent['model_id']!='gobshite-local/wavlm-regional':
        return None
    from .accent_training import digest
    from .radio_acoustic import model_receipt
    checkpoint=Path(accent['path'])
    path=checkpoint.parent/'training-result.jsonl'
    receipt=read_json(path,limit=4*1024*1024)
    files=model_receipt(checkpoint)
    if (receipt.get('schema')!='gobshite.accent-training-result.v1'
            or receipt.get('model')!=accent or receipt.get('model_files')!=files
            or accent['revision']!=digest(files) or receipt.get('reload_verified') is not True):
        raise PermissionError('Missing or inconsistent local accent training receipt')
    audio=receipt.get('input_audio_hashes')
    groups=receipt.get('input_group_hashes')
    if any(not isinstance(seq,list) or not seq or any(not isinstance(h,str) or not HEX.fullmatch(h)
            for h in seq) for seq in (audio,groups)):
        raise ValueError('Missing local training input audit')
    evaluation={r['sha256'] for _,r in rows}
    group_hashes={hashlib.sha256(r['group'].encode()).hexdigest() for _,r in rows}
    if evaluation.intersection(audio) or group_hashes.intersection(groups):
        raise PermissionError('Qualification overlaps training or development audio/groups')
    return file_hash(path)


def qualify(config,manifest,output,*,dialect,device='cpu',speech_threshold=.9,accent_threshold=.85,
            factory=AcousticScorer):
    limits=thresholds(speech_threshold,accent_threshold)
    output=Path(output).resolve()
    if output.exists():
        raise FileExistsError('Choose a new qualification receipt')
    rows,manifest_hash=manifest_rows(manifest,dialect)
    scorer=factory(config,device=device)
    if dialect not in scorer.config['dialects']:
        raise ValueError('Unsupported acoustic target')
    training_receipt_sha256=local_training_receipt(scorer.config,rows)
    outcomes=[]
    from .radio_monitor import validate_score
    for wav,r in rows:
        if file_hash(wav)!=r['sha256']:
            raise ValueError('Evaluation audio changed before scoring')
        score=validate_score(scorer.score(wav,dialect),dialect)
        if score['model_revision']!=scorer.fingerprint or file_hash(wav)!=r['sha256']:
            raise ValueError('Evaluation audio or scoring identity changed')
        outcomes.append({'sha256':r['sha256'],'label':r['label'],
                         'group':hashlib.sha256(r['group'].encode()).hexdigest(),
                         'speech_score':score['speech_score'],'accent_score':score['accent_score']})
    if file_hash(Path(manifest))!=manifest_hash or load_config(config)[1]!=scorer.fingerprint:
        raise ValueError('Evaluation manifest or acoustic models changed')
    if local_training_receipt(scorer.config,rows)!=training_receipt_sha256:
        raise ValueError('Training audit changed during qualification')
    metrics=evaluate(outcomes,limits)
    report={'schema':SCHEMA,'protocol':PROTOCOL,'dialect':dialect,'fingerprint':scorer.fingerprint,
            'runtime':runtime(scorer),'thresholds':limits,'manifest_sha256':manifest_hash,
            'metrics':metrics,'outcomes':outcomes,'training_authorized':False,
            'training_receipt_sha256':training_receipt_sha256,
            'limitations':'Operator-attested independent labels/groups; no independent authentication or population accuracy claim.'}
    write_jsonl(output,[report])
    return {k:v for k,v in report.items() if k!='outcomes'}


def check_qualification(path,scorer,dialect,speech_threshold,accent_threshold):
    # Receipt is a local operator-owned record, not a signature or attestation
    # service. Recompute the gate from case outcomes and bind exact runtime.
    report=read_json(path,limit=4*1024*1024)
    limits=thresholds(speech_threshold,accent_threshold)
    if (report.get('schema')!=SCHEMA or report.get('protocol')!=PROTOCOL or report.get('dialect')!=dialect
            or report.get('fingerprint')!=scorer.fingerprint or report.get('runtime')!=runtime(scorer)
            or report.get('thresholds')!=limits or report.get('training_authorized') is not False
            or not isinstance(report.get('outcomes'),list) or len(report['outcomes'])>2000):
        raise PermissionError('Qualification does not match scorer, dialect, runtime or thresholds')
    if getattr(scorer,'config',{}).get('accent',{}).get('model_id')=='gobshite-local/wavlm-regional':
        audit=Path(scorer.config['accent']['path']).parent/'training-result.jsonl'
        if report.get('training_receipt_sha256')!=file_hash(audit):
            raise PermissionError('Qualification training audit mismatch')
    metrics=evaluate(report['outcomes'],limits)
    if metrics!=report.get('metrics') or not metrics['passes']:
        raise PermissionError('Acoustic selection qualification failed')
    return file_hash(Path(path))
