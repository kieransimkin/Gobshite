"""Bind shared StemLab quality contexts to the private native synthesis block."""
from __future__ import annotations

import re
from .synthesis_audio import Block, activity

SCHEMA = 'gobshite.synthesis-quality-evidence.v1'


def _api():
    try:
        from stemlab import speech_quality
    except ImportError as exc:
        raise ImportError('Install a released StemLab with speech-quality support') from exc
    if speech_quality.PROTOCOL != 'stemlab-speech-quality-v1':
        raise RuntimeError('Unsupported StemLab speech quality protocol')
    return speech_quality


def DNSMOSQuality(*args, progress=None, **kwargs):
    with activity('Loading pinned local StemLab P.835 quality model', progress):
        return _api().DNSMOSQuality(*args, **kwargs)


def evidence(block, rows, frames, provenance, analysis_sha256):
    if (not isinstance(block, Block) or not isinstance(analysis_sha256, str)
            or not re.fullmatch(r'[0-9a-f]{64}',analysis_sha256)):
        raise ValueError('Expected source-bound quality observations')
    api = _api()
    meta = api.validate_provenance(provenance)
    intervals = api.native_intervals(rows, frames, meta, rate=block.rate,
                                     start=block.start, frames=block.frames)
    return {'schema':SCHEMA,'session':block.session,'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'native_rate':block.rate,
            'analysis_frames':frames,'analysis_wav_sha256':analysis_sha256,
            'intervals':intervals,'provenance':meta,
            'status':'estimated' if intervals else 'insufficient-context',
            'calibrated_quality_verified':False,'training_eligible':False}
