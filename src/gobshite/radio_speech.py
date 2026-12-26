"""Speech/music selection without requiring a regional accent classifier."""
from __future__ import annotations

import hashlib
import json
import math

from .radio_acoustic import REVISION, model_receipt, read_json, read_pcm

SCHEMA='gobshite.radio-speech.v1'


def stemlab_events():
    try:
        from stemlab import speech_events
    except ImportError as exc:
        raise ImportError('Install a released StemLab with speech-events support: uv sync --extra radio') from exc
    if getattr(speech_events,'PROTOCOL',None)!='stemlab-speech-events-v1':
        raise RuntimeError('Unsupported StemLab speech events protocol')
    return speech_events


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
    fp=hashlib.sha256(json.dumps({'config':cfg,'files':files,'protocol':'stemlab-speech-events-v1'},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return cfg,fp


def summarize(windows,frames,cfg):
    """Compatibility adapter for the previous lower-case window receipt shape."""
    api=stemlab_events()
    return api.summarize([{'frames':w['frames'],'events':{
        label:w[label.lower()] for label in ('Speech','Music','Singing')}} for w in windows],frames,
        speech_threshold=cfg['speech_event_threshold'],music_threshold=cfg['music_event_threshold'],
        min_clean_fraction=cfg['min_clean_fraction'])


class SpeechGate:
    def __init__(self,config,*,device='cpu'):
        self.config,self.fingerprint=load_config(config)
        self.api=stemlab_events()
        from stemlab import __version__ as stemlab_version
        self.stemlab_version=stemlab_version
        self.classifier=self.api.SpeechEventClassifier(self.config['path'],device=device)
        if load_config(config)[1]!=self.fingerprint:
            raise ValueError('Speech model files changed during load')

    def score(self,wav):
        import numpy as np
        pcm=read_pcm(wav)
        signal=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
        windows=self.classifier.score_windows(signal,window_seconds=self.config['window_seconds'])
        return {**self.api.summarize(windows,len(signal),
                    speech_threshold=self.config['speech_event_threshold'],
                    music_threshold=self.config['music_event_threshold'],
                    min_clean_fraction=self.config['min_clean_fraction']),
                'model_id':self.config['model_id'],'model_fingerprint':self.fingerprint,
                'backend':'stemlab.speech_events','stemlab_version':self.stemlab_version,
                'thresholds':{k:self.config[k] for k in ('speech_event_threshold','music_event_threshold','min_clean_fraction')},
                'accent_confirmed':False,'training_eligible':False}
