"""Bounded, explainable delivery candidates from StemLab acoustic evidence.

Pitch/loudness are relative within a reviewed turn. They are not speaker
identity, emotion, dialect authenticity, phonetic stress or laughter labels.
All times in the public candidate records are original source frame indices.
"""
from __future__ import annotations

from bisect import bisect_left
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path, PurePosixPath
from statistics import median

SCHEMA = 'gobshite.stemlab-flourishes.v1'
MODEL = 'swift_f0'
PERIOD = .016
MAX_SECONDS = 120
MAX_ROWS = 8000
MAX_JSON = 4 * 1024 * 1024
MAX_CANDIDATES = 8
CONFIDENCE = .85
LABELS = {'pitch-rise-candidate', 'pitch-fall-candidate', 'pitch-excursion-candidate',
          'dynamic-emphasis-candidate', 'untranscribed-voicing-candidate'}
BAD_ALIGNMENT = {'decoder-repetition', 'language-mismatch', 'timestamp-beyond-crop',
                 'missing-word-timing', 'low-word-confidence'}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def quantile(values, fraction):
    data = sorted(values)
    position = fraction * (len(data) - 1)
    i = int(position)
    return data[i] + (position - i) * (data[min(i+1, len(data)-1)] - data[i])


def local_pitch(crop, output, *, rate, frames):
    """Invoke the existing offline StemLab evidence runner; no downloads/fallback.

    SwiftF0 ships its model with the explicitly installed optional package.
    The worker is bounded by StemLab's timeout and runs on CPU. Never accept
    backend executable paths or model IDs from an API request.
    """
    from stemlab.analysis.evidence.registry import EvidenceConfig
    from stemlab.analysis.evidence.runner import analyze_path
    from .geezer_media import file_hash

    digest = file_hash(crop)
    cfg = EvidenceConfig(models=(MODEL,), target='master', device='cpu',
                         allow_downloads=False, timeout_seconds=120, continue_on_error=False)
    report = analyze_path(crop, output, config=cfg)
    if (report.get('schema') != 'stemlab.evidence-models.v1' or report.get('status') != 'completed'
            or report.get('source_sha256') != digest or report.get('sample_rate') != rate
            or report.get('frames') != frames or report.get('models_requested') != [MODEL]
            or report.get('errors') or report.get('skipped')):
        raise ValueError('Incomplete or mismatched StemLab acoustic report')
    items = report.get('analyses', [])
    if len(items) != 1:
        raise ValueError('Expected one acoustic analysis of the attributed crop')
    item = items[0]
    if (item.get('model') != MODEL or item.get('status') != 'completed' or item.get('source_sha256') != digest
            or item.get('sample_rate') != rate or item.get('source_frames') != frames):
        raise ValueError('StemLab acoustic source mismatch')
    files = [v for v in item.get('files', []) if isinstance(v, str) and PurePosixPath(v).name == 'pitch.json']
    if len(files) != 1:
        raise ValueError('Expected one native pitch result')
    relative = PurePosixPath(files[0])
    if relative.is_absolute() or '..' in relative.parts or '\\' in files[0] or ':' in files[0]:
        raise ValueError('Invalid acoustic result path')
    current = output
    for part in relative.parts:
        current = current / part
        if current.is_symlink() or current.is_junction():
            raise ValueError('Acoustic result links are not supported')
    if not current.is_file() or not current.resolve().is_relative_to(output.resolve()):
        raise ValueError('Acoustic result outside scratch directory')
    with current.open('rb') as stream:
        raw = stream.read(MAX_JSON+1)
    if len(raw) > MAX_JSON or file_hash(crop) != digest:
        raise ValueError('Acoustic output too large or crop changed')
    return json.loads(raw), {'stemlab_version': version('danceflow-stemlab'),
                             'backend_version': item.get('backend', {}).get('package_version'),
                             'crop_sha256': digest, 'pitch_report_sha256': hashlib.sha256(raw).hexdigest()}


def frames_from_payload(payload, *, duration):
    """Validate the 16 ms StemLab contract. Nonfinite F0/level is missing data."""
    if (not finite(duration) or not 0 < duration <= MAX_SECONDS or not isinstance(payload, dict)
            or payload.get('model') != MODEL or payload.get('frame_period_seconds') != PERIOD):
        raise ValueError('Unexpected pitch evidence format')
    rows = payload.get('frames_data')
    if (not isinstance(rows, list) or type(payload.get('frames')) is not int
            or payload['frames'] != len(rows) or len(rows) > MAX_ROWS
            or len(rows) > math.ceil(duration / PERIOD) + 3):
        raise ValueError('Unexpected pitch evidence frame count')
    last = -1.0
    result = []
    for row in rows:
        t, pitch, confidence, loudness = (row[k] for k in ('time','pitch_hz','confidence','loudness_db'))
        if (not finite(t) or not 0 <= t <= duration + PERIOD or t <= last
                or not finite(confidence) or not 0 <= confidence <= 1):
            raise ValueError('Invalid acoustic timestamp or confidence')
        last = t
        if t >= duration:
            continue
        # Plausible speech F0 only. Drop octave-extreme/uncertain points, and
        # allow missing numeric values in otherwise well-formed native results.
        voiced = confidence >= CONFIDENCE and finite(pitch) and 50 <= pitch <= 1000
        result.append((float(t), 12 * math.log2(pitch/100) if voiced else None,
                       float(loudness) if voiced and finite(loudness) and -180 <= loudness <= 60 else None,
                       float(confidence)))
    return result


def word_gaps(evidence, *, rate, first, last):
    """Only infer untranscribed voicing with usable, complete ASR word timing."""
    if (not evidence or evidence.get('schema') != 'gobshite.stemlab-speech.v1'
            or evidence.get('source_sample_rate') != rate or BAD_ALIGNMENT & set(evidence.get('flags', []))):
        return None
    # A gap between ASR segments is not automatically an omitted vocalisation.
    # We only inspect intervals between reliable, timed adjacent words.
    words = []
    for segment in evidence['segments']:
        if not segment.get('words'):
            return None
        for w in segment['words']:
            a,b,p = w['start_seconds'],w['end_seconds'],w['probability']
            if not all(finite(v) for v in (a,b,p)) or b <= a or not .65 <= p <= 1:
                return None
            words.append((round(a*rate), round(b*rate)))
    if len(words) < 2:
        return None
    ordered = sorted(words)
    # Overlaps can reflect uncertain alignment. Merge before inspecting gaps.
    merged = []
    for a,b in ordered:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    margin = round(.12*rate)
    return [(max(first,a[1]+margin), min(last,b[0]-margin)) for a,b in zip(merged,merged[1:])
            if min(last,b[0]-margin)-max(first,a[1]+margin) >= .35*rate]


def detect(payload, provenance, *, rate, start_frame, end_frame, evidence=None):
    """Rank bounded relative acoustic candidates without claiming phonetics.

    Robust 0.8/1.6 s windows require substantial observed, confident voicing.
    Relative F0 is in semitones, level in the backend's own dB units. No
    comparison between recording gains or people is made.
    """
    if (type(rate) is not int or not 8000 <= rate <= 96000 or type(start_frame) is not int
            or type(end_frame) is not int or not 0 <= start_frame < end_frame):
        raise ValueError('Invalid source clock')
    duration = (end_frame-start_frame)/rate
    rows = frames_from_payload(payload,duration=duration)
    valid = [r for r in rows if r[1] is not None]
    base_pitch = median(r[1] for r in valid) if len(valid) >= 50 else None
    levels = [r[2] for r in valid if r[2] is not None]
    base_level = median(levels) if len(levels) >= 50 else None
    times = [r[0] for r in rows]
    candidates = []

    def add(label, a, b, score, measures, count):
        first = start_frame + round(a*rate)
        last = min(end_frame, start_frame + round(b*rate))
        if not start_frame <= first < last <= end_frame:
            return
        # Evidence span remains exact; context is bounded by the attributed turn.
        pad = rate//5
        rec = {'schema': SCHEMA, 'model': MODEL, **provenance,
               'label': label, 'event_start_frame': first, 'event_end_frame': last,
               'confidence_threshold': CONFIDENCE, 'voiced_frames': count,
               'measurements': {k:round(v,3) for k,v in measures.items()}}
        candidates.append({'start_frame':max(start_frame,first-pad),'end_frame':min(end_frame,last+pad),
                           'label':label,'note':'StemLab acoustic review candidate; listen to verify delivery',
                           'acoustic_observations':[rec],'score':score})

    if base_pitch is not None:
        for width in (.8, 1.6):
            for step in range(max(0, int((duration-width)/.32)+1)):
                a=step*.32; b=a+width
                if b > duration+1e-9:
                    continue
                window=rows[bisect_left(times,a):bisect_left(times,b)]
                voiced=[r for r in window if r[1] is not None]
                if len(voiced) < math.ceil(.7*width/PERIOD):
                    continue
                # Ignore sparse/missing native timestamps and long unvoiced breaks.
                if any(y[0]-x[0] > .13 for x,y in zip(voiced,voiced[1:])):
                    continue
                head=[r[1] for r in voiced if r[0]<a+width/3]
                tail=[r[1] for r in voiced if r[0]>=b-width/3]
                pitches=[r[1] for r in voiced]; span=quantile(pitches,.9)-quantile(pitches,.1)
                if min(len(head),len(tail)) >= 8:
                    change=median(tail)-median(head)
                    if abs(change)>=5:
                        add('pitch-rise-candidate' if change>0 else 'pitch-fall-candidate',a,b,
                            abs(change)/5,{'change_semitones':change,'p90_p10_semitones':span},len(voiced))
                deviation=median(pitches)-base_pitch
                if abs(deviation)>=5 and span<=6:
                    add('pitch-excursion-candidate',a,b,abs(deviation)/5,
                        {'median_offset_semitones':deviation,'p90_p10_semitones':span},len(voiced))
                lv=[r[2] for r in voiced if r[2] is not None]
                if base_level is not None and len(lv)>=math.ceil(.7*len(voiced)):
                    delta=median(lv)-base_level
                    if delta>=6:
                        add('dynamic-emphasis-candidate',a,b,delta/6,{'median_level_above_turn_db':delta},len(voiced))

    gaps = word_gaps(evidence,rate=rate,first=start_frame,last=end_frame)
    for a,b in gaps or []:
        x,y=(a-start_frame)/rate,(b-start_frame)/rate
        group=[]
        def emit_group(group):
            if group and group[-1][0]-group[0][0]+PERIOD >= .35:
                left=group[0][0]; right=min(y,group[-1][0]+PERIOD,left+4)
                add('untranscribed-voicing-candidate',left,right,1.1,
                    {'voiced_duration_seconds':right-left},len([r for r in group if r[0]<right]))
        for row in rows[bisect_left(times,x):bisect_left(times,y)]:
            if row[1] is None or (group and row[0]-group[-1][0] > .04):
                emit_group(group);group=[]
            if row[1] is not None:
                group.append(row)
        emit_group(group)

    # Suppress weaker overlapping observations of the same kind, but do not
    # discard a distinct delivery feature merely because its window overlaps.
    # Merge distinct measurements into bounded passages (at most 4.4 seconds).
    selected=[]
    for c in sorted(candidates,key=lambda v:(-v['score'],v['start_frame'],v['label'],v['end_frame'])):
        obs=c['acoustic_observations'][0]
        if any(o['label']==obs['label'] and o['event_start_frame']<obs['event_end_frame']
               and obs['event_start_frame']<o['event_end_frame'] for x in selected for o in x['acoustic_observations']):
            continue
        overlapping=next((x for x in selected if x['start_frame']<c['end_frame'] and c['start_frame']<x['end_frame']
                          and max(x['end_frame'],c['end_frame'])-min(x['start_frame'],c['start_frame'])<=4.4*rate
                          and len(x['acoustic_observations'])<8),None)
        if overlapping:
            overlapping['start_frame']=min(overlapping['start_frame'],c['start_frame'])
            overlapping['end_frame']=max(overlapping['end_frame'],c['end_frame'])
            overlapping['acoustic_observations'].append(obs)
        elif len(selected)<MAX_CANDIDATES:
            selected.append({k:v for k,v in c.items() if k!='score'})
    return {'schema':SCHEMA,'model':MODEL,'voiced_frames':len(valid),'frames':len(rows),
            'word_gap_analysis':gaps is not None,'candidates':sorted(selected,key=lambda c:c['start_frame'])}


def combine(lexical, acoustic):
    """Preserve lexical priority, merge contained acoustic observations.

    Reserve up to four slots for distinct acoustic events when both sorts of
    evidence are present; keep the existing eight-clip budget per segment.
    """
    lexical=sorted(lexical,key=lambda c:(c['label']!='colloquialism',c['start_frame']))
    chosen = [dict(c) for c in (lexical[:4] if acoustic else lexical)]
    for c in acoustic:
        overlap=next((x for x in chosen if x['start_frame']<c['end_frame'] and c['start_frame']<x['end_frame']),None)
        if overlap and all(overlap['start_frame']<=o['event_start_frame']<o['event_end_frame']<=overlap['end_frame'] for o in c['acoustic_observations']):
            overlap.setdefault('acoustic_observations',[]).extend(c['acoustic_observations'])
        elif len(chosen)<MAX_CANDIDATES:
            # Different acoustic evidence may legitimately overlap a phrase.
            chosen.append(c)
    for c in lexical:
        if len(chosen)>=MAX_CANDIDATES:
            break
        if not any(x['start_frame']<c['end_frame'] and c['start_frame']<x['end_frame'] for x in chosen):
            chosen.append(c)
    return sorted(chosen,key=lambda c:c['start_frame'])
