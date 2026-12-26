"""Use StemLab's speech/VAD/word-timing contract, not a second ASR engine."""
from __future__ import annotations

from importlib.metadata import version
import math
from pathlib import Path


def local_model(model_dir: Path):
    for name in ('model.bin', 'config.json', 'tokenizer.json'):
        p=model_dir/name
        if not p.is_file() or p.is_symlink() or p.is_junction():
            raise FileNotFoundError('Complete local CTranslate2 model required')
    return model_dir


def analyse(path, model_dir, device, *, vad_mode='speech', analyser=None):
    """Only the explicitly supplied local snapshot; StemLab owns all audio analysis.

    Caller owns the private scratch tree. StemLab 1.18.1's speech.py contract is
    isolate_and_transcribe(..., whisper_model, device, vad_mode, language).
    """
    local_model(model_dir)
    if analyser is None:
        from stemlab.speech import isolate_and_transcribe as analyser
        release=version('danceflow-stemlab')
    else:
        release='fixture'
    result=analyser(path,path.parent/'stemlab',whisper_model=str(model_dir),device=device,
                    condition_on_previous_text=False,vad_mode=vad_mode,language='en')
    if not isinstance(result,dict) or result.get('device')!=device or result.get('vad_mode')!=vad_mode:
        raise ValueError('StemLab returned unexpected device or analysis mode')
    if not isinstance(result.get('segments'),list) or not isinstance(result.get('repetition_diagnostics'),dict):
        raise ValueError('Unexpected StemLab speech result')
    return result,release


def timing_evidence(report, release, *, rate, start_frame, end_frame, audio_sha256):
    """Normalize native times onto the original WAV clock; never invent alignment."""
    origin=start_frame/rate
    duration=(end_frame-start_frame)/rate
    def time_value(v):
        if type(v) not in (float,int) or not math.isfinite(v) or v<0 or v>duration+0.1:
            raise ValueError('StemLab timestamp outside supplied range')
        return float(v)
    segments=[]; total_words=0; flags=[]
    diagnostics=report['repetition_diagnostics']
    if diagnostics.get('suspicious_decoder_repetition') is True:
        flags.append('decoder-repetition')
    lang=report.get('language')
    if lang!='en': flags.append('language-mismatch')
    def interval(row):
        a,b=time_value(row['start']),time_value(row['end'])
        if b<a: raise ValueError('Reversed StemLab interval')
        if b>duration: flags.append('timestamp-beyond-crop')
        return {'start_seconds':origin+a,'end_seconds':origin+b}
    for s in report['segments']:
        text=s['text']
        if not isinstance(text,str) or not text.strip(): continue
        word_rows=[]
        for w in s.get('words',[]):
            total_words+=1
            if total_words>4000: raise ValueError('Too many words')
            prob=w.get('probability')
            if type(prob) not in (int,float) or not math.isfinite(prob) or not 0<=prob<=1:
                raise ValueError('Invalid word probability')
            word=w['word']
            if not isinstance(word,str) or not word.strip() or len(word)>256: raise ValueError('Invalid timed word')
            if prob<0.5: flags.append('low-word-confidence')
            word_rows.append({**interval(w),'word':word,'probability':prob})
        if not word_rows: flags.append('missing-word-timing')
        segments.append({**interval(s),'text':text.strip(),'words':word_rows})
        if len(segments)>1000: raise ValueError('Too many segments')
    transcript=' '.join(s['text'] for s in segments)
    return transcript,{'schema':'gobshite.stemlab-speech.v1','stemlab_version':release,'crop_sha256':audio_sha256,
                      'source_sample_rate':rate,'source_start_frame':start_frame,'source_end_frame':end_frame,
                      'vad_mode':report['vad_mode'],'language':lang,'device':report['device'],
                      'flags':sorted(set(flags)),'segments':segments}
