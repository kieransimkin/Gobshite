"""Pinned shared ASR and explicit regional pronunciation hypotheses.

No inferred accent, speaker identity, verified phones or synthesis admission.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .synthesis_audio import Block, activity, analyse_prepared

HEX = re.compile(r'[0-9a-f]{64}')
SCHEMA = 'gobshite.regional-phone-lexicon.v1'


def snapshot(path):
    """Hash a bounded dedicated local CTranslate2 snapshot before and after ASR."""
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or path.is_junction() or not path.is_dir():
        raise ValueError('Require an absolute regular ASR model directory')
    files = {}
    for p in path.iterdir():
        if len(files) >= 64 or p.is_symlink() or p.is_junction() or not p.is_file():
            raise ValueError('Require a bounded flat ASR model snapshot without links')
        if not 0 < p.stat().st_size <= 8*1024**3:
            raise ValueError('Invalid ASR model file size')
        h = hashlib.sha256()
        with p.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024**2), b''):
                h.update(chunk)
        files[p.name] = h.hexdigest()
    if not {'model.bin','config.json','tokenizer.json'} <= files.keys():
        raise ValueError('Incomplete local ASR snapshot')
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


class PinnedASR:
    def __init__(self, model, *, device, expected_fingerprint):
        self.model = Path(model)
        if device not in ('cpu','cuda') or not isinstance(expected_fingerprint,str) or not HEX.fullmatch(expected_fingerprint):
            raise ValueError('Explicit device and pinned ASR fingerprint required')
        self.device = device
        self.fingerprint = expected_fingerprint

    def score(self, block, analysis, *, progress=None):
        with activity('Verifying pinned ASR model files',progress):
            if snapshot(self.model) != self.fingerprint:
                raise ValueError('ASR snapshot differs from pinned fingerprint')
        report = analyse_prepared(block,analysis,self.model,self.device,progress=progress)
        with activity('Rechecking ASR model files',progress):
            if snapshot(self.model) != self.fingerprint:
                raise ValueError('ASR snapshot changed during inference')
        return {**report,'model_fingerprint':self.fingerprint}


def normalize_word(text):
    # Only strip external punctuation; preserve apostrophes and internal word structure.
    return unicodedata.normalize('NFC',text).casefold().strip(' \t\r\n.,!?;:"“”‘’()[]{}')


def load_lexicon(path):
    path = Path(path)
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Require a regular local pronunciation lexicon')
    with path.open('rb') as f:
        raw=f.read(1024**2+1)
    if len(raw)>1024**2:
        raise ValueError('Pronunciation lexicon exceeds size limit')
    obj=json.loads(raw)
    if (not isinstance(obj,dict) or set(obj)!={'schema','sources','words'} or obj['schema']!=SCHEMA
            or not isinstance(obj['sources'],dict) or not 1<=len(obj['sources'])<=100
            or not isinstance(obj['words'],dict) or not 1<=len(obj['words'])<=5000):
        raise ValueError('Invalid regional pronunciation lexicon')
    for ident,source in obj['sources'].items():
        if (not isinstance(ident,str) or not ident or not isinstance(source,dict)
                or set(source)!={'citation','url','scope'} or any(not isinstance(v,str) or not 1<=len(v)<=1000 for v in source.values())
                or not source['url'].startswith('https://')):
            raise ValueError('Require bounded bibliographic provenance')
    words={}
    for word,row in obj['words'].items():
        if (not isinstance(word,str) or not word or len(word)>100 or normalize_word(word)!=word
                or not isinstance(row,dict) or set(row)!={'variants','sources','lexical_set'}
                or not isinstance(row['sources'],list) or not row['sources']
                or any(not isinstance(v,str) or v not in obj['sources'] for v in row['sources'])
                or row['lexical_set'] not in ('BATH','STRUT','FOOT','TRAP','other')
                or not isinstance(row['variants'],list) or not 1<=len(row['variants'])<=12):
            raise ValueError('Invalid lexicon word or source reference')
        variants=[]
        for variant in row['variants']:
            if (not isinstance(variant,list) or not 1<=len(variant)<=64
                    or any(not isinstance(p,str) or not p or len(p)>64 or p.startswith('<') for p in variant)):
                raise ValueError('Invalid explicit IPA phone hypothesis')
            variants.append(tuple(variant))
        if len(set(variants))!=len(variants):
            raise ValueError('Duplicate pronunciation hypothesis')
        words[word]=tuple(variants)
    return words,hashlib.sha256(raw).hexdigest()


def automatic_requests(block, asr, lexicon):
    """Conservative whole-block ASR-to-phone handoff; no invented word boundaries."""
    if (not isinstance(block,Block) or asr.get('native_pcm_sha256')!=block.pcm_sha256
            or asr.get('session')!=block.session or asr.get('native_start')!=block.start
            or asr.get('native_end')!=block.end or not isinstance(asr.get('words'),list)):
        raise ValueError('ASR receipt does not match source block')
    dictionary,digest=load_lexicon(lexicon)
    result=[]
    report={'lexicon_sha256':digest,'status':'pending','known':0,'unknown':0,'edge_or_low_confidence':0,
            'pronunciation_verified':False}
    if asr.get('flags'):
        report['status']='asr-flagged'
        return [],report
    if len(asr['words'])>300:
        raise ValueError('Too many ASR words for bounded phone pass')
    last=block.start
    for word in asr['words']:
        a,b=word['start'],word['end']
        if not last<=a<b<=block.end:
            report['status']='ambiguous-word-clock'
            return [],report
        last=b
        if word['touches_block_edge'] or not word['inside_core'] or word['confidence']<.65:
            report['edge_or_low_confidence']+=1
            continue
        variants=dictionary.get(normalize_word(word['text']),())
        report['known' if variants else 'unknown']+=1
        result.append({'start':a,'end':b,'variants':[list(v) for v in variants]})
    report['status']='requested' if result else 'no-safe-words'
    return result,report
