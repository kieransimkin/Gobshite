"""Optional local ASR of explicitly attributed, permitted audio ranges.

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
          'register','material_kind','attribution_evidence','speaker_confirmed','year','context'}
REQUIRED = FIELDS-{'year','context','device'}


def params(root, values):
    if set(values)-FIELDS or REQUIRED-set(values):
        raise ValueError('Expected attributed audio range and local model parameters')
    p=dict(values)
    p.setdefault('device','cpu')
    if p['device'] not in ('cpu','cuda'):
        raise ValueError('Choose cpu or cuda explicitly')
    a,b=p['start_ms'],p['end_ms']
    if type(a) is not int or type(b) is not int or not 0<=a<b<=24*60*60*1000 or b-a>120000:
        raise ValueError('Audio range must be positive and at most 120 seconds')
    if not workspace_path(root,p['audio']).is_file() or not workspace_path(root,p['asr_model']).is_dir():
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


def whisper(crop_path, model_dir, device):
    # A missing tokenizer can cause the underlying library to fetch it even
    # when the model weights are local. Require a complete local model.
    if not all((model_dir/name).is_file() for name in ('model.bin','config.json','tokenizer.json')):
        raise FileNotFoundError('Complete local CTranslate2 model, including tokenizer.json, required')
    from faster_whisper import WhisperModel
    model=WhisperModel(str(model_dir),device=device,compute_type='int8' if device=='cpu' else 'float16',local_files_only=True)
    segments,_=model.transcribe(str(crop_path),language='en',vad_filter=False,condition_on_previous_text=False)
    return ' '.join(s.text.strip() for s in segments if s.text.strip())


def transcribe(intake, values, *, recognizer=whisper):
    p=params(intake.root,values)
    item=p.pop('item_id'); audio=workspace_path(intake.root,p.pop('audio')); model=workspace_path(intake.root,p.pop('asr_model'))
    start,end,device=p.pop('start_ms'),p.pop('end_ms'),p.pop('device')
    # Record provenance without paths or personal voice identifiers.
    user_context=p.get('context','')
    if user_context: text(user_context,'audio context',120)
    p['context']=(user_context+'; local ASR; audio range '+str(start)+'–'+str(end)+' ms').strip('; ')
    # Fail before reading audio or loading ASR weights if rights/certification are absent.
    intake.prepare_segment(item,**p)
    with tempfile.TemporaryDirectory(prefix='geezer-asr-',dir=intake.r.path.parent) as tmp:
        target=Path(tmp)/'segment.wav'; crop(audio,target,start,end)
        p['context']+='; WAV slice SHA-256 '+hashlib.sha256(target.read_bytes()).hexdigest()
        transcript=text(recognizer(target,model,device),'ASR transcript',16000,preserve=True)
    # Check rights and attribution again after inference, in case permission changed.
    return intake.ingest(item,transcript=transcript,**p)
