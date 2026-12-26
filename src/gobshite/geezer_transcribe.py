"""Optional StemLab ASR of explicitly attributed, permitted audio ranges.

No voice embeddings, diarisation/identification or automatic attribution. The
operator supplies the interval and evidence; the transcript is pending review.
"""
from pathlib import Path
import hashlib
import tempfile
import wave

from .daemon_ops import workspace_path
from .geezers import text

FIELDS = {'item_id','audio','asr_model','start_ms','end_ms','device','grant_id','dialect','segment_id','era',
          'register','material_kind','attribution_evidence','speaker_confirmed','year','context','vad_mode','clip_grant_id'}
REQUIRED = FIELDS-{'year','context','device','vad_mode','clip_grant_id'}


def params(root, values, *, approved_audio=None):
    if set(values)-FIELDS or REQUIRED-set(values):
        raise ValueError('Expected attributed audio range and local model parameters')
    p=dict(values)
    if 'clip_grant_id' in p:
        from .geezers import key
        key(p['clip_grant_id'])
    p.setdefault('device','cpu')
    p.setdefault('vad_mode','speech')
    if p['vad_mode'] not in ('speech','full'):
        raise ValueError('Choose StemLab speech or full input mode')
    if p['device'] not in ('cpu','cuda'):
        raise ValueError('Choose cpu or cuda explicitly')
    a,b=p['start_ms'],p['end_ms']
    if type(a) is not int or type(b) is not int or not 0<=a<b<=24*60*60*1000 or b-a>120000:
        raise ValueError('Audio range must be positive and at most 120 seconds')
    if not (approved_audio if approved_audio is not None else workspace_path(root,p['audio'])).is_file() or not workspace_path(root,p['asr_model']).is_dir():
        raise FileNotFoundError('Local WAV and ASR model directory required')
    return p


def crop(source, dest, start_ms, end_ms):
    with wave.open(str(source),'rb') as f:
        if f.getcomptype()!='NONE' or f.getsampwidth()!=2 or f.getnchannels() not in (1,2) or not 8000<=f.getframerate()<=96000:
            raise ValueError('Expected 16-bit PCM WAV, mono/stereo, 8–96 kHz')
        rate=f.getframerate(); start=start_ms*rate//1000; end=end_ms*rate//1000
        if not start<end<=f.getnframes():
            raise ValueError('Interval outside WAV')
        f.setpos(start); frames=f.readframes(end-start)
        if len(frames)!=(end-start)*f.getnchannels()*f.getsampwidth():
            raise ValueError('Incomplete audio range')
        with wave.open(str(dest),'wb') as out:
            out.setnchannels(f.getnchannels()); out.setsampwidth(f.getsampwidth()); out.setframerate(rate); out.writeframes(frames)
        return rate,start,end


def transcribe(intake, values, *, recognizer=None, approved_asset=None, clip_library=None):
    approved_audio=approved_asset[0] if approved_asset else None
    p=params(intake.root,values,approved_audio=approved_audio)
    item=p.pop('item_id'); relative_audio=p.pop('audio')
    audio=approved_audio if approved_audio is not None else workspace_path(intake.root,relative_audio)
    model=workspace_path(intake.root,p.pop('asr_model'))
    start,end,device=p.pop('start_ms'),p.pop('end_ms'),p.pop('device')
    vad_mode=p.pop('vad_mode')
    clip_grant=p.pop('clip_grant_id',None)
    # Record provenance without paths or personal voice identifiers.
    user_context=p.get('context','')
    if user_context: text(user_context,'audio context',120)
    p['context']=(user_context+'; local audio analysis; audio range '+str(start)+'–'+str(end)+' ms').strip('; ')
    # Fail before reading audio or loading ASR weights if rights/certification are absent.
    intake.prepare_segment(item,**p)
    source_digest=None
    if clip_grant:
        from .geezer_media import file_hash, MAX_BYTES
        if clip_library is None or audio.stat().st_size>MAX_BYTES:
            raise ValueError('Audio retention unavailable or source too large')
        source_digest=file_hash(audio)
    with tempfile.TemporaryDirectory(prefix='geezer-asr-',dir=intake.r.path.parent) as tmp:
        target=Path(tmp)/'segment.wav'; rate,first,last=crop(audio,target,start,end)
        digest=hashlib.sha256(target.read_bytes()).hexdigest()
        p['context']+='; WAV slice SHA-256 '+digest
        evidence=None
        if recognizer is None:
            from .stemlab_audio import analyse, timing_evidence
            report,release=analyse(target,model,device,vad_mode=vad_mode)
            transcript,evidence=timing_evidence(report,release,rate=rate,start_frame=first,end_frame=last,audio_sha256=digest)
            p['context']+='; StemLab speech analysis'
            if approved_asset:
                evidence['source_asset_id']=approved_asset[1]['id']
                evidence['source_asset_sha256']=approved_asset[1]['sha256']
            elif source_digest:
                evidence['source_asset_sha256']=source_digest
        else:
            # Compatibility seam for existing offline fixture recognisers.
            transcript=recognizer(target,model,device)
        transcript=text(transcript,'ASR transcript',16000,preserve=True)
    if approved_asset:
        from .geezer_media import file_hash
        if file_hash(audio)!=approved_asset[1]['sha256']:
            raise ValueError('Approved source changed during transcription')
    if source_digest and file_hash(audio)!=source_digest:
        raise ValueError('Source changed during transcription')
    # Check rights and attribution again after inference, in case permission changed.
    sample=intake.r.ingest(transcript=transcript,audio_analysis=evidence,**intake.prepare_segment(item,**p))
    if clip_grant:
        try:
            clips=clip_library.auto(audio,clip_grant,sample['id'],evidence,p['dialect']) if evidence else []
            sample.update(clip_status='captured' if clips else 'no-eligible-suggestions',clip_ids=[c['id'] for c in clips])
        except (OSError,ValueError,RuntimeError) as exc:
            sample.update(clip_status='blocked',clip_reason=type(exc).__name__)
    return sample
