"""Source-clock acoustic observations for pending synthesis collection.

Native PCM measurements and StemLab outputs are observations, not calibrated
speech quality, independent alignment, diarization or consent. In particular
spectral energy is not proof of usable bandwidth and AST scores are not MOS.
"""
from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path
import shutil
import tempfile

from .synthesis_audio import (ANALYSIS_RATE, Block, _write_wave, activity,
                              analysis_copy, wav_info)

SCHEMA = 'gobshite.synthesis-acoustic-evidence.v1'
LABELS = ('Speech', 'Music', 'Singing')


def _db(power):
    return round(10 * math.log10(max(float(power), 1e-16)), 4)


def native_measurements(block, *, window_ms=500):
    """Exhaustive disjoint windows; measure all native channels independently.

    The 99%-energy frequency is an exploratory spectral diagnostic (not a
    bandwidth floor). Use Hann-windowed, DC-removed 40 ms frames with 50%
    overlap. Short tail frames use their actual length for normalization.
    """
    if not isinstance(block, Block) or type(window_ms) is not int or not 100 <= window_ms <= 1000:
        raise ValueError('Require bounded native PCM measurement windows')
    import numpy as np
    raw = np.frombuffer(block.pcm, dtype='<i2').reshape(-1, block.channels)
    size = max(1, block.rate * window_ms // 1000)
    fft_n = 1 << (max(2, block.rate * 40 // 1000)-1).bit_length()
    frame_n = max(2, block.rate * 40 // 1000)
    frequencies = np.fft.rfftfreq(fft_n, 1/block.rate)
    rows = []
    for first in range(0, block.frames, size):
        last = min(first+size, block.frames)
        pcm = raw[first:last]
        x = pcm.astype(np.float64)/32768
        # Clipping counts are per frame (any channel); stereo cannot hide
        # overload or high frequencies via cancellation in a mono downmix.
        clip = np.any((pcm == -32768) | (pcm == 32767), axis=1)
        channel_rows = []
        for signal in x.T:
            power = np.zeros(len(frequencies), dtype=np.float64)
            for a in range(0, len(signal), max(1, frame_n//2)):
                frame = signal[a:a+frame_n]
                if len(frame) < 2:
                    continue
                tapered = (frame-frame.mean())*np.hanning(len(frame))
                p = np.abs(np.fft.rfft(tapered, n=fft_n))**2
                power += p / len(frame)
                if a+frame_n >= len(signal):
                    break
            total = float(power.sum())
            spectral = None
            above = None
            if total > 1e-12:
                i = min(len(frequencies)-1, int(np.searchsorted(np.cumsum(power), .99*total)))
                spectral = round(float(frequencies[i]), 2)
                if block.rate/2 > 8000:
                    above = round(float(power[frequencies >= 8000].sum()/total), 8)
            channel_rows.append({'rms_dbfs':_db(np.mean(signal**2)),
                                 'peak_dbfs':_db(np.max(signal**2)),
                                 'dc_offset':round(float(signal.mean()), 8),
                                 'spectral_energy_99_hz':spectral,
                                 'energy_fraction_above_8khz':above})
        correlation = None
        if block.channels == 2:
            a,b = x.T
            a,b = a-a.mean(),b-b.mean()
            norm = float(np.linalg.norm(a)*np.linalg.norm(b))
            if norm > 1e-12:
                correlation = round(float(np.clip(np.dot(a,b)/norm,-1,1)),6)
        rows.append({'start':block.start+first, 'end':block.start+last,
                     'clipped_frame_fraction':float(clip.mean()),
                     'zero_frame_fraction':float(np.all(pcm==0,axis=1).mean()),
                     'stereo_correlation':correlation, 'channels':channel_rows})
    return rows


def _map_boundary(block, offset, frames):
    # Use one rounding rule for shared edges, and bind the final edge exactly.
    # A resampling-duration discrepancy must already have been checked.
    if offset == frames:
        return block.end
    return block.start + offset*block.rate//ANALYSIS_RATE


def event_intervals(block, windows, analysis_frames):
    """Validate StemLab v1 contiguous intervals; keep raw sigmoid scores."""
    if (not isinstance(block,Block) or type(analysis_frames) is not int or analysis_frames<=0
            or abs(analysis_frames*block.rate-block.frames*ANALYSIS_RATE)>block.rate
            or not isinstance(windows,list) or not 1<=len(windows)<=100):
        raise ValueError('Invalid speech-event clock or bounded result')
    cursor = 0
    rows = []
    for row in windows:
        if not isinstance(row,dict) or set(row)!={'start_sample','end_sample','frames','events'}:
            raise ValueError('Invalid StemLab event window')
        a,b,n = (row[k] for k in ('start_sample','end_sample','frames'))
        if (any(type(v) is not int for v in (a,b,n)) or a!=cursor
                or not a<b<=analysis_frames or n!=b-a or n>10*ANALYSIS_RATE):
            raise ValueError('Incomplete or overlapping speech-event coverage')
        scores = row['events']
        if (not isinstance(scores,dict) or set(scores)!=set(LABELS)
                or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in scores.values())):
            raise ValueError('Invalid speech-event scores')
        lo,hi = (_map_boundary(block,x,analysis_frames) for x in (a,b))
        if not block.start<=lo<hi<=block.end:
            raise ValueError('Event interval outside native block')
        rows.append({'start':lo,'end':hi,'scores':dict(scores)})
        cursor=b
    if cursor!=analysis_frames:
        raise ValueError('Incomplete speech-event coverage')
    return rows


def pitch_observations(block, payload, analysis_frames):
    """Use existing SwiftF0 validator; no emotion or speaker labels."""
    from .vocal_flourishes import frames_from_payload
    if (type(analysis_frames) is not int or analysis_frames<=0
            or abs(analysis_frames*block.rate-block.frames*ANALYSIS_RATE)>block.rate):
        raise ValueError('Invalid pitch analysis clock')
    rows=frames_from_payload(payload,duration=analysis_frames/ANALYSIS_RATE)
    result=[]
    last=-1
    for t,semitones,loudness,confidence in rows:
        position=block.start+math.floor(Fraction(str(t))*block.rate)
        if position>=block.end:
            continue
        if position<=last:
            raise ValueError('Nonmonotonic pitch source clock')
        result.append({'frame':position,'f0_hz':None if semitones is None else round(100*2**(semitones/12),4),
                       'loudness_db':loudness,'confidence':confidence})
        last=position
    return result


class StemLabEventProvider:
    """Resident local AST model with pinned snapshot and explicit device."""
    def __init__(self,config,*,device,expected_fingerprint,progress=None):
        from .radio_speech import SpeechGate
        if device not in ('cpu','cuda'):
            raise ValueError('Explicit event model device required')
        import re
        if not isinstance(expected_fingerprint,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_fingerprint):
            raise ValueError("Expected pinned event model SHA-256")
        path=Path(config)
        if path.is_symlink() or path.is_junction() or not path.is_file():
            raise ValueError("Use a regular local speech-event configuration")
        self.path=path.resolve(strict=True)
        from .radio_speech import load_config
        with activity('Checking and loading pinned local StemLab event model',progress):
            _,fp=load_config(self.path)
            if fp!=expected_fingerprint:
                raise ValueError('Event model fingerprint differs from configured snapshot')
            self.gate=SpeechGate(self.path,device=device)
        if self.gate.fingerprint!=expected_fingerprint:
            raise ValueError('Event model changed during load')
        self.device=device
        self.fingerprint=expected_fingerprint

    def score(self,signal):
        from .radio_speech import load_config
        if load_config(self.path)[1]!=self.fingerprint:
            raise ValueError('Event model changed before inference')
        windows=self.gate.classifier.score_windows(signal,window_seconds=self.gate.config['window_seconds'])
        if load_config(self.path)[1]!=self.fingerprint:
            raise ValueError('Event model changed during inference')
        return windows,{'backend':'stemlab.speech_events','version':self.gate.stemlab_version,
                        'model_fingerprint':self.fingerprint,'device':self.device}


def observe(block, *, scratch_root, events=None, pitch=False, diarizer=None, quality=None,
            phones=None, phone_words=None, asr=None, lexicon=None, executable=None,
            converter=analysis_copy, progress=None):
    """Measure native PCM and optionally call explicit resident event/pitch providers.

    No network or persistence outside owned scratch. Consumers must keep the
    work on a serialized local worker. Optional unavailable providers fail the
    request, rather than filling missing evidence with zeros. Measurements alone
    never construct a synthesis_selection.Quality or independently aligned Turn.
    """
    if not isinstance(block,Block) or type(pitch) is not bool:
        raise ValueError('Invalid acoustic observation request')
    if ((phones is None and (phone_words is not None or lexicon is not None))
            or (phones is not None and phone_words is None and (asr is None or lexicon is None))
            or (phone_words is not None and (lexicon is not None or not phone_words))):
        raise ValueError('Supply both phoneme provider and explicit windows, or ASR with lexicon')
    if asr is not None:
        from .synthesis_shared import PinnedASR
        if not isinstance(asr, PinnedASR):
            raise ValueError('Require a pinned local ASR provider')
    with activity('Measuring native waveform and spectrum',progress):
        waveform=native_measurements(block)
    report={'schema':SCHEMA,'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'rate':block.rate,'channels':block.channels,'start':block.start,'end':block.end,
            'core_start':block.core_start,'core_end':block.core_end,
            'waveform':waveform,'events':None,'pitch':None,'diarization':None,
            'quality':None,'phones':None,'asr':None,'phone_request':None,'analysis':None,
            'calibrated_quality_verified':False,'diarization_verified':False,
            'independent_alignment_verified':False,'training_eligible':False}
    if events is None and not pitch and diarizer is None and quality is None and phones is None and asr is None:
        return report
    root=Path(scratch_root)
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ValueError('Use a private existing scratch directory')
    executable=executable or shutil.which('ffmpeg')
    if not executable:
        raise FileNotFoundError('FFmpeg required for local acoustic analysis')
    import hashlib
    import wave
    import numpy as np
    with tempfile.TemporaryDirectory(prefix='.synthesis-observe-',dir=root) as tmp:
        native,analysis=Path(tmp)/'native.wav',Path(tmp)/'analysis.wav'
        _write_wave(native,block.pcm,block.rate,block.channels)
        with activity('Deriving acoustic analysis copy',progress):
            converter(native,analysis,executable)
        rate,channels,frames=wav_info(analysis)
        if (rate,channels)!=(ANALYSIS_RATE,1) or abs(frames*block.rate-block.frames*ANALYSIS_RATE)>block.rate:
            raise ValueError('Acoustic analysis copy duration or format mismatch')
        digest=hashlib.sha256(analysis.read_bytes()).hexdigest()
        report['analysis']={'rate':rate,'frames':frames,'wav_sha256':digest}
        if asr is not None:
            report['asr']=asr.score(block,analysis,progress=progress)
            if report['asr']['analysis_wav_sha256']!=digest:
                raise ValueError('ASR evidence differs from shared analysis input')
        if events is not None or diarizer is not None or quality is not None or phones is not None:
            with wave.open(str(analysis),'rb') as f:
                raw=f.readframes(frames)
            if len(raw)!=frames*2:
                raise ValueError('Incomplete acoustic analysis PCM')
            signal=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768
        if events is not None:
            with activity('Running local StemLab speech and music detector',progress):
                windows,provenance=events.score(signal.copy())
            if (not isinstance(provenance,dict) or set(provenance)!={'backend','version','model_fingerprint','device'}
                    or provenance['backend']!='stemlab.speech_events'
                    or provenance['device'] not in ('cpu','cuda')
                    or not isinstance(provenance['version'],str) or not 1<=len(provenance['version'])<=100
                    or not isinstance(provenance['model_fingerprint'],str)
                    or len(provenance['model_fingerprint'])!=64
                    or any(c not in '0123456789abcdef' for c in provenance['model_fingerprint'])):
                raise ValueError('Invalid speech-event provenance')
            report['events']={'intervals':event_intervals(block,windows,frames),'provenance':dict(provenance)}
        if diarizer is not None:
            from .synthesis_diarization import evidence
            with activity('Running local anonymous speaker activity detection',progress):
                segments,provenance=diarizer.score(signal.copy())
            report['diarization']=evidence(block,segments,frames,provenance,digest)
        if quality is not None:
            from .synthesis_quality import evidence
            with activity('Running local StemLab perceptual quality estimation',progress):
                rows,provenance=quality.score(signal.copy())
            report['quality']=evidence(block,rows,frames,provenance,digest)
        if phones is not None and phone_words is None:
            from .synthesis_shared import automatic_requests
            phone_words,report['phone_request']=automatic_requests(block,report['asr'],lexicon)
        if phones is not None and phone_words:
            from .synthesis_phones import requests, evidence
            if frames>30*ANALYSIS_RATE:
                raise ValueError('Phone analysis requires a complete block of at most 30 seconds')
            requested=requests(block,phone_words,frames)
            with activity('Comparing local StemLab pronunciation hypotheses',progress):
                rows,provenance=phones.score(signal.copy(),requested)
            report['phones']=evidence(block,phone_words,rows,frames,provenance,digest)
        if pitch:
            from .vocal_flourishes import local_pitch
            with activity('Running local StemLab SwiftF0 pitch evidence',progress):
                payload,provenance=local_pitch(analysis,Path(tmp)/'pitch',rate=rate,frames=frames)
            if (not isinstance(provenance,dict)
                    or set(provenance)!={'stemlab_version','backend_version','crop_sha256','pitch_report_sha256'}
                    or provenance['crop_sha256']!=digest
                    or not isinstance(provenance['stemlab_version'],str)
                    or not 1<=len(provenance['stemlab_version'])<=100
                    or (provenance['backend_version'] is not None and
                        (not isinstance(provenance['backend_version'],str) or len(provenance['backend_version'])>100))
                    or not isinstance(provenance['pitch_report_sha256'],str)
                    or len(provenance['pitch_report_sha256'])!=64
                    or any(c not in '0123456789abcdef' for c in provenance['pitch_report_sha256'])):
                raise ValueError('Invalid or mismatched pitch provenance')
            report['pitch']={'frames':pitch_observations(block,payload,frames),'provenance':provenance}
        if hashlib.sha256(analysis.read_bytes()).hexdigest()!=digest:
            raise ValueError('Acoustic analysis WAV changed')
    return report
