"""Gobshite source receipt adapter for shared StemLab diarization."""
from __future__ import annotations

from collections import Counter
import re

from .synthesis_audio import Block, activity

SCHEMA = 'gobshite.synthesis-diarization.v1'
BACKEND = 'sherpa-onnx-offline-diarization'
HEX = re.compile(r'[0-9a-f]{64}')


def _api():
    try:
        from stemlab import speech_diarization
    except ImportError as exc:
        raise ImportError('Install a released StemLab with speech-diarization support') from exc
    if speech_diarization.PROTOCOL != 'stemlab-speech-diarization-v1':
        raise RuntimeError('Unsupported StemLab diarization protocol')
    return speech_diarization


def SherpaDiarizer(*args, progress=None, **kwargs):
    """Compatibility factory; model loading and inference belong to StemLab."""
    with activity('Loading pinned local StemLab diarization models', progress):
        return _api().SherpaDiarizer(*args, **kwargs)


def activity_intervals(block, segments, analysis_frames):
    if not isinstance(block, Block):
        raise ValueError('Expected native PCM block')
    return _api().activity_intervals(segments, analysis_frames, rate=block.rate,
                                     start=block.start, frames=block.frames)


def evidence(block, segments, analysis_frames, provenance, analysis_sha256):
    if not isinstance(analysis_sha256, str) or not HEX.fullmatch(analysis_sha256):
        raise ValueError('Invalid analysis WAV provenance')
    provenance = _api().validate_provenance(provenance)
    intervals = activity_intervals(block, segments, analysis_frames)
    counts = Counter()
    for row in intervals:
        counts[row['activity']] += row['end']-row['start']
    return {'schema':SCHEMA, 'session':block.session, 'native_pcm_sha256':block.pcm_sha256,
            'native_start':block.start,'native_end':block.end,'native_rate':block.rate,
            'analysis_wav_sha256':analysis_sha256,'analysis_frames':analysis_frames,
            'cluster_scope':'block-only','intervals':intervals,'activity_frames':dict(counts),
            'provenance':dict(provenance),'diarization_verified':False,
            'speaker_identity_verified':False,'training_eligible':False}
