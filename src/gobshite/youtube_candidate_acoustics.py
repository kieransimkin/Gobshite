"""Candidate-local acoustic diagnostics, not an admission decision.

Reuse existing native waveform, StemLab quality and radio acoustic adapters.
No geographic metadata enters model inputs; a location only selects an exact
supported accent hypothesis to score, not an independently established label.
"""
import math
from pathlib import Path
import shutil
import tempfile

from . import youtube_audio as audio
from . import youtube_speaker_candidates as candidates
from .synthesis_audio import Block, _write_wave, analysis_copy, wav_info

SCHEMA='gobshite.youtube-candidate-acoustics.v1'


def local(value, *, directory=False):
    p=Path(value)
    if (not p.is_absolute() or p.resolve()!=p or p.is_symlink() or p.is_junction()
            or not (p.is_dir() if directory else p.is_file())):
        raise ValueError('Require canonical provisioned candidate model paths')
    return p


def protected_paths(cfg):
    """Validate optional model provisioning and return every protected input."""
    if 'candidate_analysis' not in cfg:
        return []
    spec=cfg['candidate_analysis']
    if not isinstance(spec,dict) or not spec or not set(spec)<={'quality','accent'}:
        raise ValueError('Invalid candidate analysis configuration')
    paths=[]
    if 'quality' in spec:
        q=spec['quality']
        if (not isinstance(q,dict) or set(q)!={'model_path','model_sha256','runtime_version'}
                or not isinstance(q['model_sha256'],str) or not audio.HEX.fullmatch(q['model_sha256'])
                or not isinstance(q['runtime_version'],str) or not 1<=len(q['runtime_version'])<=80):
            raise ValueError('Require pinned quality model')
        paths.append(local(q['model_path']))
    if 'accent' in spec:
        a=spec['accent']
        if (not isinstance(a,dict) or set(a)!={'config','expected_fingerprint'}
                or not isinstance(a['expected_fingerprint'],str) or not audio.HEX.fullmatch(a['expected_fingerprint'])):
            raise ValueError('Require pinned acoustic scorer')
        p=local(a['config'])
        raw=audio.load_json(p,256*1024)
        paths.extend([p,local(raw['speech']['path'],directory=True),
                      local(raw['accent']['path'],directory=True)])
    return paths


def providers(cfg):
    spec=cfg.get('candidate_analysis',{})
    models={}
    if 'quality' in spec:
        from .synthesis_quality import DNSMOSQuality
        models['quality']=DNSMOSQuality(**spec['quality'])
    if 'accent' in spec:
        from .radio_acoustic import AcousticScorer
        scorer=AcousticScorer(spec['accent']['config'],device=cfg['device'])
        if scorer.fingerprint!=spec['accent']['expected_fingerprint']:
            raise ValueError('Acoustic scorer differs from configured fingerprint')
        models['accent']=scorer
    return models


def hypothesis(row,scorer):
    """Only an unambiguous origin/upbringing/birthplace and exact model label."""
    from .radio_acoustic import canonical_label, ALIASES
    if row['multiple_strongest_places'] or row['evidence_priority']>1:
        return None
    places={canonical_label(c['place']) for c in row['origin_claims']
            if candidates.PRIORITY[c['claim_kind']]==row['evidence_priority']}
    if len(places)!=1:
        return None
    place=next(iter(places))
    choices=[d for d in scorer.config['dialects']
             if place in {canonical_label(x) for x in ALIASES.get(d,{d})}]
    return choices[0] if len(choices)==1 else None


def native_block(parent,row):
    a,b=row['native_frames']
    if (any(type(v) is not int for v in (a,b)) or not parent.core_start<=a<b<=parent.core_end
            or not 3*parent.rate<=b-a<=20*parent.rate
            or row['rate']!=parent.rate or row['channels']!=parent.channels
            or row['source_block_pcm_sha256']!=parent.pcm_sha256
            or row['acoustic_qualified'] is not False or row['training_authorized'] is not False
            or row['review_required'] is not True):
        raise ValueError('Candidate differs from source core')
    block=Block(parent.session,parent.rate,parent.channels,a,a,b,parent.slice(a,b))
    if block.pcm_sha256!=row['pcm_sha256']:
        raise ValueError('Candidate PCM changed')
    return block


def check_observation(block,obs,quality_spec):
    expected={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
              **{k:getattr(block,k) for k in ('rate','channels','start','end','core_start','core_end')}}
    if (obs.get('schema')!='gobshite.synthesis-acoustic-evidence.v1'
            or any(obs.get(k)!=v for k,v in expected.items())
            or obs.get('training_eligible') is not False
            or not isinstance(obs.get('waveform'),list) or not obs['waveform']):
        raise ValueError('Candidate observation differs from native input')
    q=obs.get('quality')
    if quality_spec is None:
        if q is not None:
            raise ValueError('Unconfigured quality evidence')
        return
    shared=obs['analysis']
    if (not isinstance(q,dict) or q.get('schema')!='gobshite.synthesis-quality-evidence.v1'
            or q.get('native_pcm_sha256')!=block.pcm_sha256
            or q.get('session')!=block.session or q.get('native_rate')!=block.rate
            or q.get('native_start')!=block.start or q.get('native_end')!=block.end
            or q.get('analysis_wav_sha256')!=shared['wav_sha256']
            or q.get('analysis_frames')!=shared['frames']
            or q.get('provenance',{}).get('model_sha256')!=quality_spec['model_sha256']
            or q.get('status') not in ('estimated','insufficient-context')
            or q.get('training_eligible') is not False
            or q.get('calibrated_quality_verified') is not False):
        raise ValueError('Quality observation differs from configured native input')


def accent_evidence(block,row,scorer,spec,scratch,*,converter=analysis_copy):
    if scorer is None:
        return {'status':'not-configured'}
    dialect=hypothesis(row,scorer)
    if dialect is None:
        return {'status':'unsupported-or-ambiguous-origin'}
    if scorer.fingerprint!=spec['expected_fingerprint']:
        raise ValueError('Acoustic scorer fingerprint changed')
    executable=shutil.which('ffmpeg')
    if not executable:
        raise FileNotFoundError('FFmpeg required for candidate acoustic scoring')
    with tempfile.TemporaryDirectory(prefix='.candidate-accent-',dir=scratch) as directory:
        native=Path(directory)/'native.wav'
        wav=Path(directory)/'analysis.wav'
        _write_wave(native,block.pcm,block.rate,block.channels)
        converter(native,wav,executable)
        rate,channels,frames=wav_info(wav)
        if ((rate,channels)!=(16000,1) or abs(frames*block.rate-block.frames*16000)>block.rate):
            raise ValueError('Candidate accent analysis copy differs from native clock')
        pin=audio.file_sha(wav)
        from .radio_monitor import validate_score
        score=validate_score(scorer.score(wav,dialect),dialect)
        if (score['model_revision']!=scorer.fingerprint
                or score['model_id']!=scorer.config['accent']['model_id']
                or audio.file_sha(wav)!=pin):
            raise ValueError('Accent score provenance changed')
    return {'status':'hypothesis-scored','score':score,'analysis_wav_sha256':pin,
            'analysis_frames':frames,'qualification_verified':False,'accent_verified':False}


def measure(parent,proposal,cfg,models,*,scratch,guard=lambda:None,observer=None,converter=analysis_copy):
    if (proposal.get('schema')!=candidates.SCHEMA or proposal.get('training_authorized') is not False
            or not isinstance(proposal.get('rows'),list) or len(proposal['rows'])>6):
        raise ValueError('Invalid bounded candidate proposal')
    spec=cfg.get('candidate_analysis',{})
    if set(models)!=set(spec):
        raise ValueError('Candidate models differ from provisioned configuration')
    if observer is None:
        from .synthesis_acoustics import observe
        observer=observe
    seen=set()
    rows=[]
    for row in proposal['rows']:
        guard()
        block=native_block(parent,row)
        if any(a<block.end and block.start<b for a,b in seen):
            raise ValueError('Overlapping candidate ownership')
        seen.add((block.start,block.end))
        obs=observer(block,scratch_root=scratch,quality=models.get('quality'))
        check_observation(block,obs,spec.get('quality'))
        accent=accent_evidence(block,row,models.get('accent'),spec.get('accent'),scratch,converter=converter)
        guard()
        rows.append({'candidate_sha256':audio.digest(row),'native_frames':[block.start,block.end],
                     'pcm_sha256':block.pcm_sha256,'observation':obs,'observation_sha256':audio.digest(obs),
                     'quality_status':obs['quality']['status'] if obs.get('quality') else 'not-configured',
                     'accent':accent,'acoustic_qualified':False,'review_required':True,
                     'training_authorized':False})
    return {'schema':SCHEMA,'proposal_sha256':audio.digest(proposal),'rows':rows,'training_authorized':False}
