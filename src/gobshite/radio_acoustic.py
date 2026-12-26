"""Local acoustic model inference for selective radio collection.

No station, transcript, speaker identity or geographical metadata enters scoring.
No implicit downloads or remote code. A broad accent label is not a local dialect.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import wave

from .geezer_media import file_hash
from .style import DIALECTS

RATE = 16000
SCHEMA = 'gobshite.radio-acoustic.v1'
PROTOCOL = 'acoustic-window-v2-stemlab'
HEX = re.compile(r'[0-9a-f]{64}')
REVISION = re.compile(r'[0-9a-f]{40,64}')
# Only literal canonical labels or well-established exact equivalents. Generic
# LABEL_0 and broad regional labels cannot be relabelled as city accents.
ALIASES = {'scouse': {'scouse','liverpool','liverpudlian'},
           'geordie': {'geordie','newcastle upon tyne'},
           'glaswegian': {'glaswegian','glasgow'},
           'mancunian': {'mancunian','manchester'},
           'brummie': {'brummie','birmingham'},
           'potteries': {'potteries','stoke on trent'},
           'brighton': {'brighton'},
           'sheffield': {'sheffield'},
           'leeds': {'leeds'}}
# Broad and sociolinguistic targets are not interchangeable.
def canonical_label(value):
    return ' '.join(re.sub(r'[-_]',' ',value.casefold()).split())


def read_json(path, limit=256*1024):
    with Path(path).open('rb') as f:
        data=f.read(limit+1)
    if len(data)>limit:
        raise ValueError('Configuration exceeds size limit')
    obj=json.loads(data)
    if not isinstance(obj,dict):
        raise ValueError('Expected JSON object')
    return obj


def model_receipt(root):
    root=Path(root)
    if not root.is_absolute() or not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ValueError('Use an absolute local model directory, not a link')
    # Standard HF snapshots may contain links to the immutable blob cache.
    # Hash resolved file bytes; never execute code or allow pickle weights.
    files={}
    for name in ('config.json','preprocessor_config.json','model.safetensors','model.safetensors.index.json'):
        p=root/name
        if p.is_file():
            files[name]=file_hash(p)
    for p in sorted(root.glob('model-*-of-*.safetensors')):
        if p.is_file():
            files[p.name]=file_hash(p)
    if not {'config.json','preprocessor_config.json'}<=files.keys() or not any(n.endswith('.safetensors') for n in files):
        raise ValueError('Model requires local config, feature extractor and safetensors weights')
    if 'model.safetensors.index.json' in files:
        index=read_json(root/'model.safetensors.index.json',limit=16*1024*1024)
        mapping=index.get('weight_map')
        if not isinstance(mapping,dict) or not mapping or any(
                not isinstance(v,str) or v not in files or not v.endswith('.safetensors') for v in mapping.values()):
            raise ValueError('Unsafe or incomplete sharded model')
    return files


def load_config(path):
    cfg=read_json(path)
    if set(cfg)!={'schema','speech','accent','dialects','window_seconds','speech_event_threshold','music_event_threshold'} or cfg['schema']!=SCHEMA:
        raise ValueError('Invalid acoustic configuration schema')
    if type(cfg['window_seconds']) is not int or not 3<=cfg['window_seconds']<=10:
        raise ValueError('Use acoustic windows of 3–10 seconds')
    for key in ('speech_event_threshold','music_event_threshold'):
        v=cfg[key]
        if type(v) not in (float,int) or not math.isfinite(v) or not 0<v<1:
            raise ValueError('Invalid event threshold')
    receipts={}
    for key in ('speech','accent'):
        m=cfg[key]
        if (not isinstance(m,dict) or set(m)!={'path','model_id','revision'}
                or not isinstance(m['model_id'],str) or not 1<=len(m['model_id'])<=160
                or not isinstance(m['revision'],str) or not REVISION.fullmatch(m['revision'])
                or not isinstance(m['path'],str)):
            raise ValueError('Explicit local model identity and pinned revision required')
        receipts[key]=model_receipt(m['path'])
    mappings=cfg['dialects']
    if not isinstance(mappings,dict) or not mappings:
        raise ValueError('Explicit dialect-to-acoustic-label mapping required')
    labels=read_json(Path(cfg['accent']['path'])/'config.json').get('id2label')
    if not isinstance(labels,dict) or not labels or not all(isinstance(v,str) for v in labels.values()):
        raise ValueError('Accent model must declare class labels')
    seen=set()
    for dialect,label in mappings.items():
        if dialect not in DIALECTS or not isinstance(label,str) or label not in labels.values():
            raise ValueError('Unsupported dialect or missing acoustic model label')
        allowed=ALIASES.get(dialect,{canonical_label(dialect)})
        if canonical_label(label) not in allowed or label in seen:
            raise ValueError('Broad or ambiguous acoustic label cannot be mapped to a different dialect')
        seen.add(label)
    frozen={'config':cfg,'model_files':receipts,'protocol':PROTOCOL}
    digest=hashlib.sha256(json.dumps(frozen,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return cfg,digest


def read_pcm(path):
    with wave.open(str(path),'rb') as f:
        frames=f.getnframes()
        if (f.getframerate()!=RATE or f.getnchannels()!=1 or f.getsampwidth()!=2
                or f.getcomptype()!='NONE' or not RATE*3<=frames<=RATE*120):
            raise ValueError('Expected 3–120 seconds of mono 16 kHz PCM16 WAV')
        data=f.readframes(frames)
    if len(data)!=frames*2:
        raise ValueError('Incomplete WAV')
    return data


def window_bounds(frames,seconds):
    # Equal length windows avoid an unscored short tail.
    n=math.ceil(frames/(seconds*RATE))
    return [(i*frames//n,(i+1)*frames//n) for i in range(n)]


def combine(windows, frames):
    """Duration-weighted clean-speech coverage; conservative accent consistency.

    Windows with music or insufficient speech do not contribute accent votes.
    Lower-quartile target score makes a single strong speaker insufficient.
    Scores are model outputs, not calibrated probabilities of a person's origin.
    """
    clean=[w for w in windows if w['clean']]
    speech=sum(w['frames'] for w in clean)/frames
    values=sorted(w['accent'] for w in clean)
    accent=values[(len(values)-1)//4] if values else 0.0
    return speech,accent


class AcousticScorer:
    def __init__(self, config, *, device='cpu'):
        self.config,self.fingerprint=load_config(config)
        if device not in ('cpu','cuda'):
            raise ValueError('Use explicit cpu or cuda device')
        import numpy as np
        import torch
        from transformers import AutoFeatureExtractor, AutoModelForAudioClassification
        if device=='cuda' and not torch.cuda.is_available():
            raise RuntimeError('CUDA requested but unavailable')
        self.np,self.torch,self.device=np,torch,device
        from .radio_speech import stemlab_events
        events=stemlab_events()
        self.speech=events.SpeechEventClassifier(self.config['speech']['path'],device=device)
        self.event_api=events
        path=self.config['accent']['path']
        self.extractor=AutoFeatureExtractor.from_pretrained(path,local_files_only=True,trust_remote_code=False)
        if getattr(self.extractor,'sampling_rate',None)!=RATE:
            raise ValueError('Audio model must use 16 kHz input')
        self.model=AutoModelForAudioClassification.from_pretrained(path,local_files_only=True,
                   trust_remote_code=False,use_safetensors=True).to(device).eval()
        self.labels={str(v):int(k) for k,v in self.model.config.id2label.items()}
        if (len(self.labels)!=self.model.config.num_labels
                or set(self.labels.values())!=set(range(self.model.config.num_labels))
                or not set(self.config['dialects'].values())<=self.labels.keys()
                or len(self.labels)<2 or self.model.config.problem_type=='multi_label_classification'):
            raise ValueError('Accent classifier must expose configured mutually exclusive labels')
        if load_config(config)[1]!=self.fingerprint:
            raise ValueError('Acoustic configuration or model files changed during load')

    def _predict_accent(self,signal):
        data=self.extractor(signal,sampling_rate=RATE,return_tensors='pt')
        with self.torch.inference_mode():
            logits=self.model(**{k:v.to(self.device) for k,v in data.items()}).logits[0]
            scores=logits.softmax(dim=-1).float().cpu().tolist()
        if len(scores)!=len(self.labels) or any(not math.isfinite(v) or not 0<=v<=1 for v in scores):
            raise RuntimeError('Invalid accent model output')
        return {label:scores[i] for label,i in self.labels.items()}

    def score(self,wav,dialect):
        if dialect not in self.config['dialects']:
            raise ValueError('No exact acoustic label for requested dialect')
        data=read_pcm(wav)
        signal=self.np.frombuffer(data,dtype='<i2').astype(self.np.float32)/32768
        windows=[]
        for w in self.speech.score_windows(signal,window_seconds=self.config['window_seconds']):
            a,b=w['start_sample'],w['end_sample']
            clean=self.event_api.clean_speech(w['events'],
                speech_threshold=self.config['speech_event_threshold'],
                music_threshold=self.config['music_event_threshold'])
            score=self._predict_accent(signal[a:b])[self.config['dialects'][dialect]] if clean else 0.
            windows.append({'frames':w['frames'],'clean':clean,'accent':score})
        speech,accent=combine(windows,len(signal))
        return {'dialect':dialect,'speech_score':speech,'accent_score':accent,
                'model_id':self.config['accent']['model_id'],'model_revision':self.fingerprint}
