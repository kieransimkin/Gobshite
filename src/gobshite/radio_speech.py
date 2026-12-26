"""Speech/music selection without requiring a regional accent classifier."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from .radio_acoustic import RATE, REVISION, model_receipt, read_json, read_pcm, window_bounds

SCHEMA='gobshite.radio-speech.v1'


def load_config(path):
    cfg=read_json(path)
    if set(cfg)!={'schema','path','model_id','revision','window_seconds',
                  'speech_event_threshold','music_event_threshold','min_clean_fraction'} or cfg['schema']!=SCHEMA:
        raise ValueError('Invalid speech-only configuration')
    if (not isinstance(cfg['path'],str) or not isinstance(cfg['model_id'],str)
            or not 1<=len(cfg['model_id'])<=160 or not isinstance(cfg['revision'],str)
            or not REVISION.fullmatch(cfg['revision'])):
        raise ValueError('Explicit local model and immutable revision required')
    if type(cfg['window_seconds']) is not int or not 3<=cfg['window_seconds']<=10:
        raise ValueError('Use 3–10 second scoring windows')
    for key in ('speech_event_threshold','music_event_threshold','min_clean_fraction'):
        v=cfg[key]
        if type(v) not in (float,int) or not math.isfinite(v) or not 0<v<=1:
            raise ValueError('Invalid speech gate threshold')
    files=model_receipt(cfg['path'])
    fp=hashlib.sha256(json.dumps({'config':cfg,'files':files},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return cfg,fp


def summarize(windows,frames,cfg):
    if not frames or not windows or sum(w['frames'] for w in windows)!=frames:
        raise ValueError('Incomplete speech window coverage')
    clean=0
    for w in windows:
        if type(w['frames']) is not int or w['frames']<=0:
            raise ValueError('Invalid speech window duration')
        for key in ('speech','music','singing'):
            v=w[key]
            if type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1:
                raise ValueError('Invalid audio event score')
        if w['speech']>=cfg['speech_event_threshold'] and max(w['music'],w['singing'])<cfg['music_event_threshold']:
            clean+=w['frames']
    fraction=clean/frames
    return {'clean_fraction':fraction,'passes':fraction>=cfg['min_clean_fraction'],
            'windows':len(windows),'frames':frames}


class SpeechGate:
    def __init__(self,config,*,device='cpu'):
        self.config,self.fingerprint=load_config(config)
        if device not in ('cpu','cuda'):
            raise ValueError('Use explicit CPU or CUDA')
        import numpy as np
        import torch
        from transformers import AutoFeatureExtractor, AutoModelForAudioClassification
        if device=='cuda' and not torch.cuda.is_available():
            raise RuntimeError('CUDA requested but unavailable')
        self.np,self.torch,self.device=np,torch,device
        path=self.config['path']
        self.extractor=AutoFeatureExtractor.from_pretrained(path,local_files_only=True,trust_remote_code=False)
        self.model=AutoModelForAudioClassification.from_pretrained(path,local_files_only=True,
                   trust_remote_code=False,use_safetensors=True).to(device).eval()
        self.labels={str(v):int(k) for k,v in self.model.config.id2label.items()}
        if (getattr(self.extractor,'sampling_rate',None)!=RATE
                or self.model.config.model_type!='audio-spectrogram-transformer'
                or len(self.labels)!=self.model.config.num_labels
                or set(self.labels.values())!=set(range(self.model.config.num_labels))
                or not {'Speech','Music','Singing'}<=self.labels.keys()):
            raise ValueError('Require 16 kHz AudioSet AST speech/music/singing labels')
        if load_config(config)[1]!=self.fingerprint:
            raise ValueError('Speech model files changed during load')

    def score(self,wav):
        pcm=read_pcm(wav)
        signal=self.np.frombuffer(pcm,dtype='<i2').astype(self.np.float32)/32768
        windows=[]
        for a,b in window_bounds(len(signal),self.config['window_seconds']):
            inputs=self.extractor(signal[a:b],sampling_rate=RATE,return_tensors='pt')
            with self.torch.inference_mode():
                logits=self.model(**{k:v.to(self.device) for k,v in inputs.items()}).logits[0]
                scores=logits.sigmoid().float().cpu().tolist()
            if len(scores)!=len(self.labels):
                raise RuntimeError('Unexpected speech model output')
            windows.append({'frames':b-a,**{k.lower():scores[self.labels[k]] for k in ('Speech','Music','Singing')}})
        return {**summarize(windows,len(signal),self.config),
                'model_id':self.config['model_id'],'model_fingerprint':self.fingerprint,
                'thresholds':{k:self.config[k] for k in ('speech_event_threshold','music_event_threshold','min_clean_fraction')},
                'accent_confirmed':False,'training_eligible':False}
