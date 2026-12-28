"""Bounded native-rate PCM windows and provisional StemLab word evidence.

No synthesis training admission, inferred speaker identity or invented detector
scores. Native here means decoded sample rate/channels, not lossless broadcast.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

ANALYSIS_RATE = 16000
MAX_RATE = 96000
MAX_SECONDS = 90
MAX_NATIVE_BYTES = 64 * 1024**2


def _format(rate, channels):
    if type(rate) is not int or not 8000 <= rate <= MAX_RATE or type(channels) is not int or channels not in (1, 2):
        raise ValueError('Require native mono/stereo PCM16 at 8–96 kHz')
    return channels * 2


@dataclass(frozen=True)
class Block:
    session: str
    rate: int
    channels: int
    start: int
    core_start: int
    core_end: int
    pcm: bytes

    def __post_init__(self):
        width = _format(self.rate, self.channels)
        if (not isinstance(self.session, str) or not self.session or len(self.session) > 128
                or not isinstance(self.pcm, bytes) or not self.pcm or len(self.pcm) % width
                or len(self.pcm) > self.rate * MAX_SECONDS * width
                or any(type(v) is not int for v in (self.start, self.core_start, self.core_end))
                or not 0 <= self.start <= self.core_start < self.core_end <= self.end):
            raise ValueError('Invalid native PCM block or ownership interval')

    @property
    def frames(self):
        return len(self.pcm) // (self.channels * 2)

    @property
    def end(self):
        return self.start + self.frames

    @property
    def pcm_sha256(self):
        return hashlib.sha256(self.pcm).hexdigest()

    def slice(self, first, last):
        """Exact untouched interleaved PCM; bounds are session-relative frames."""
        if type(first) is not int or type(last) is not int or not self.start <= first < last <= self.end:
            raise ValueError('Slice outside native block')
        width = self.channels * 2
        return self.pcm[(first-self.start)*width:(last-self.start)*width]


class NativeBuffer:
    """Overlapping windows with disjoint core ownership and bounded memory.

    Feed contiguous, frame-aligned PCM. On a decoder reconnect/dropout/format
    change create a NEW buffer with a new session ID, never bridge a gap.
    The caller drains ready blocks after each append; overflow fails closed.
    """
    def __init__(self, session, rate, channels, *, core_seconds=20, context_seconds=2, capacity_seconds=90, first_frame=0):
        self.width = _format(rate, channels)
        if (not isinstance(session,str) or not session or len(session)>128
                or any(type(v) is not int for v in (core_seconds,context_seconds,capacity_seconds,first_frame))
                or not 1 <= core_seconds <= 30 or not 1 <= context_seconds <= 5
                or not core_seconds+2*context_seconds <= capacity_seconds <= MAX_SECONDS or first_frame<0):
            raise ValueError('Invalid bounded native buffer policy')
        self.session,self.rate,self.channels = session,rate,channels
        self.core,self.context = core_seconds*rate,context_seconds*rate
        self.capacity = capacity_seconds*rate*self.width
        self.first = self.cursor = self.next_input = first_frame
        self.data = bytearray()

    def append(self, pcm, *, start_frame):
        if type(start_frame) is not int or start_frame != self.next_input:
            raise ValueError('Native stream discontinuity; start a new session')
        if not isinstance(pcm,bytes) or not pcm or len(pcm)%self.width:
            raise ValueError('Expected complete interleaved PCM frames')
        if len(self.data)+len(pcm)>self.capacity:
            raise BufferError('Native audio buffer full; drain or end session without silently dropping frames')
        self.data.extend(pcm)
        self.next_input += len(pcm)//self.width

    def pop_ready(self):
        core_end=self.cursor+self.core
        end=core_end+self.context
        if end>self.next_input:
            return None
        block=Block(self.session,self.rate,self.channels,self.first,self.cursor,core_end,
                    bytes(self.data[:(end-self.first)*self.width]))
        self.cursor=core_end
        retain=max(self.first,self.cursor-self.context)
        del self.data[:(retain-self.first)*self.width]
        self.first=retain
        return block

    @property
    def uncommitted_frames(self):
        return self.next_input-self.cursor


@contextmanager
def activity(phase, progress=None):
    """Heartbeats for blocking decoding and inference; never log speech or paths."""
    emit=progress or (lambda msg: print(msg,file=sys.stderr,flush=True))
    start=time.monotonic()
    stop=threading.Event()
    def announce():
        emit(f'gobshite: {phase} ({time.monotonic()-start:.1f}s elapsed)')
    def beat():
        while not stop.wait(10):
            announce()
    announce()
    worker=threading.Thread(target=beat,daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set(); worker.join()


def wav_info(path, *, max_seconds=MAX_SECONDS):
    path=Path(path)
    if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size>MAX_NATIVE_BYTES:
        raise ValueError('Require bounded regular WAV')
    with wave.open(str(path),'rb') as f:
        rate,channels,frames=f.getframerate(),f.getnchannels(),f.getnframes()
        width=_format(rate,channels)
        if f.getsampwidth()!=2 or f.getcomptype()!='NONE' or not 0<frames<=max_seconds*rate:
            raise ValueError('Require bounded uncompressed PCM16 WAV')
        # Verify the declared frame extent without allocating the entire WAV.
        f.setpos(frames-1)
        if len(f.readframes(1))!=width:
            raise ValueError('Truncated native WAV')
    return rate,channels,frames


def decode_native(raw, destination, fmt, seconds, executable, *, progress=None):
    """Offline decode of a bounded direct-stream sample; no -ar/-ac conversion."""
    raw,destination=Path(raw),Path(destination)
    if (fmt not in ('mp3','aac','ogg') or type(seconds) is not int or not 1<=seconds<=MAX_SECONDS
            or raw.is_symlink() or raw.is_junction() or not raw.is_file()
            or not 0<raw.stat().st_size<=8*1024**2 or destination.exists() or destination.is_symlink()):
        raise ValueError('Invalid bounded compressed radio sample or output')
    with activity('Decoding native-rate radio PCM',progress):
        subprocess.run([str(executable),'-nostdin','-hide_banner','-loglevel','error','-n',
            '-protocol_whitelist','file,pipe','-f',fmt,'-i',str(raw),'-map','0:a:0',
            '-vn','-sn','-dn','-t',str(seconds),'-fs',str(MAX_NATIVE_BYTES),
            '-c:a','pcm_s16le','-f','wav',str(destination)],stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,check=True,timeout=60)
    return wav_info(destination,max_seconds=seconds)


def blocks_from_wav(path, session, *, core_seconds=20, context_seconds=2):
    """Yield complete core windows; a final incomplete core is not promoted."""
    rate,channels,frames=wav_info(path)
    buffer=NativeBuffer(session,rate,channels,core_seconds=core_seconds,context_seconds=context_seconds)
    with wave.open(str(path),'rb') as f:
        position=0
        while position<frames:
            count=min(rate,frames-position)
            pcm=f.readframes(count)
            if len(pcm)!=count*buffer.width:
                raise ValueError('Native WAV changed or is truncated')
            buffer.append(pcm,start_frame=position)
            position+=count
            while (block:=buffer.pop_ready()) is not None:
                yield block


def _write_wave(path, pcm, rate, channels):
    with Path(path).open('xb') as stream, wave.open(stream,'wb') as f:
        f.setparams((channels,2,rate,0,'NONE','not compressed'))
        f.writeframes(pcm)


def analysis_copy(source,destination,executable):
    subprocess.run([str(executable),'-nostdin','-hide_banner','-loglevel','error','-n',
        '-protocol_whitelist','file,pipe','-i',str(source),'-map','0:a:0','-vn','-sn','-dn',
        '-ar',str(ANALYSIS_RATE),'-ac','1','-c:a','pcm_s16le','-f','wav',str(destination)],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=45)


def _native_bounds(block, start, end, analysis_frames):
    # Convert finite ASR seconds to the analysis clock, then outward to native
    # frames using exact rational arithmetic. Do not silently clamp bad times.
    a,b=Fraction(str(start))*ANALYSIS_RATE,Fraction(str(end))*ANALYSIS_RATE
    if not 0<=a<b<=analysis_frames:
        raise ValueError('ASR interval outside analysis clock')
    lo=a*block.rate/ANALYSIS_RATE
    hi=b*block.rate/ANALYSIS_RATE
    first=block.start+lo.numerator//lo.denominator
    last=block.start+-(-hi.numerator//hi.denominator)
    if not block.start<=first<last<=block.end:
        raise ValueError('ASR interval outside native clock')
    return first,last


def analyse_block(block, model, device, *, scratch_root, executable=None, converter=analysis_copy,
                  analyser=None, progress=None):
    """Provisional word hypotheses on native clock, not qualified Turn/Quality.

    The native waveform is never replaced by the resampled or VAD-masked one.
    The caller owns permission and worker serialization; no implicit downloads.
    """
    from .stemlab_audio import analyse, local_model
    model=Path(model)
    scratch_root=Path(scratch_root)
    if (not isinstance(block,Block) or device not in ('cpu','cuda') or not model.is_absolute()
            or model.is_symlink() or model.is_junction() or not scratch_root.is_dir()
            or scratch_root.is_symlink() or scratch_root.is_junction()
            or scratch_root.resolve().is_relative_to(model.resolve())):
        raise ValueError('Require explicit local model and separate private scratch directory')
    local_model(model)
    executable=executable or shutil.which('ffmpeg')
    if not executable:
        raise FileNotFoundError('FFmpeg is required')
    analyser=analyser or analyse
    with tempfile.TemporaryDirectory(prefix='.synthesis-analysis-',dir=scratch_root) as tmp:
        native,analysis=Path(tmp)/'native.wav',Path(tmp)/'analysis.wav'
        _write_wave(native,block.pcm,block.rate,block.channels)
        with activity('Deriving mono 16 kHz analysis copy',progress):
            converter(native,analysis,executable)
        rate,channels,frames=wav_info(analysis)
        expected=Fraction(block.frames*ANALYSIS_RATE,block.rate)
        if (rate,channels)!=(ANALYSIS_RATE,1) or abs(frames-expected)>1:
            raise ValueError('Analysis resampling changed source duration')
        return analyse_prepared(block, analysis, model, device, analyser=analyser, progress=progress)


def analyse_prepared(block, analysis, model, device, *, analyser=None, progress=None):
    """Reuse an owned, unmodified analysis WAV on this block's clock."""
    from .stemlab_audio import analyse, timing_evidence, local_model
    model, analysis = Path(model), Path(analysis)
    if (not isinstance(block, Block) or device not in ('cpu','cuda') or not model.is_absolute()
            or model.is_symlink() or model.is_junction() or analysis.resolve().is_relative_to(model.resolve())):
        raise ValueError('Require explicit local ASR model and separate analysis WAV')
    local_model(model)
    rate,channels,frames=wav_info(analysis)
    if (rate,channels)!=(ANALYSIS_RATE,1) or abs(frames*block.rate-block.frames*ANALYSIS_RATE)>block.rate:
        raise ValueError('ASR analysis copy duration or format mismatch')
    digest=hashlib.sha256(analysis.read_bytes()).hexdigest()
    with activity('Running local StemLab speech analysis',progress):
        report,release=(analyser or analyse)(analysis,model,device,vad_mode='speech')
    if hashlib.sha256(analysis.read_bytes()).hexdigest()!=digest:
        raise ValueError('Analysis input changed during inference')
    _,evidence=timing_evidence(report,release,rate=ANALYSIS_RATE,start_frame=0,
                              end_frame=frames,audio_sha256=digest)
    words=[]; flags=set(evidence['flags'])
    for segment in evidence['segments']:
        for word in segment['words']:
            try:
                first,last=_native_bounds(block,word['start_seconds'],word['end_seconds'],frames)
            except ValueError:
                flags.add('unmappable-word-timing')
                continue
            # Context words remain visible to downstream boundary/diarization
            # adapters, but only an utterance owned by one core may be emitted.
            words.append({'start':first,'end':last,'text':word['word'],
                          'confidence':word['probability'],
                          'inside_core':block.core_start<=first<last<=block.core_end,
                          'touches_block_edge':first-block.start<block.rate//4 or block.end-last<block.rate//4})
    if not words:
        flags.add('no-timed-words')
    return {'schema':'gobshite.synthesis-asr-evidence.v1','session':block.session,
            'native_pcm_sha256':block.pcm_sha256,'native_rate':block.rate,'native_channels':block.channels,
            'native_start':block.start,'native_end':block.end,'core_start':block.core_start,'core_end':block.core_end,
            'analysis_wav_sha256':digest,'analysis_rate':ANALYSIS_RATE,'analysis_frames':frames,
            'stemlab_version':release,'device':device,'words':words,'flags':sorted(flags),
            'speaker_verified':False,'independent_alignment_verified':False,'training_eligible':False}


def sample_native(source_id, url, *, synthesis_permission_evidence, scratch_root, on_block,
                  seconds=60, core_seconds=20, context_seconds=2, receiver=None,
                  decoder=decode_native, progress=None, on_capture=None, programme=None):
    """One bounded direct-stream sample, with no permanent raw archive.

    Permission evidence is an explicit operator attestation for this exact
    source and use, not independently verified consent. Keep this host-local;
    a caller must separately authorize training and any persistent clip export.
    Independent captures always start a new decoded-clock session.
    """
    from uuid import uuid4
    from .radio_capture import stations, stream_url, receive, FORMATS, MAX_CAPTURE_BYTES
    if (not isinstance(synthesis_permission_evidence,str)
            or not 10<=len(synthesis_permission_evidence.strip())<=2000
            or '\0' in synthesis_permission_evidence):
        raise PermissionError('Require explicit source-specific synthesis collection and retention permission')
    source=next((s for s in stations() if s['id']==source_id),None)
    if source is None:
        raise ValueError('Choose documented radio source')
    if on_capture is not None and not callable(on_capture):
        raise ValueError('Capture metadata callback must be callable')
    if programme is not None and (not isinstance(programme,str) or not 1<=len(programme.strip())<=300):
        raise ValueError('Invalid programme label')
    stream_url(url)
    if (type(seconds) is not int or not 10<=seconds<=MAX_SECONDS
            or type(core_seconds) is not int or type(context_seconds) is not int
            or not 1<=core_seconds<=30 or not 1<=context_seconds<=5
            or core_seconds+context_seconds>seconds or not callable(on_block)):
        raise ValueError('Invalid bounded sample/window policy')
    scratch_root=Path(scratch_root)
    if not scratch_root.is_dir() or scratch_root.is_symlink() or scratch_root.is_junction():
        raise ValueError('Require private local scratch directory')
    executable=shutil.which('ffmpeg')
    if executable is None:
        raise FileNotFoundError('FFmpeg is required')
    session=uuid4().hex
    receiver=receiver or receive
    count=0; core_frames=0
    with tempfile.TemporaryDirectory(prefix='.synthesis-sample-',dir=scratch_root) as tmp:
        raw,native=Path(tmp)/'stream.raw',Path(tmp)/'native.wav'
        with activity('Receiving bounded permissioned radio sample',progress):
            fmt,started,ended,size=receiver(url,raw,seconds)
        if (fmt not in FORMATS.values() or type(size) is not int or not 0<size<=MAX_CAPTURE_BYTES
                or not raw.is_file() or raw.stat().st_size!=size):
            raise ValueError('Invalid bounded stream receipt')
        rate,channels,frames=decoder(raw,native,fmt,seconds,executable,progress=progress)
        if wav_info(native,max_seconds=seconds)!=(rate,channels,frames):
            raise ValueError('Native decode metadata differs from WAV')
        with activity('Binding native capture provenance',progress):
            receipt={'schema':'gobshite.synthesis-capture.v1','session':session,
                     'source_id':source_id,'publisher':source.get('name'),
                     'source_reference':source.get('url'),'stream_reference':url,
                     'candidate_dialects':source.get('candidate_dialects',[]),
                     'local_studio':source.get('local_studio'),'programme':programme,
                     'capture_started_utc':started,'capture_ended_utc':ended,
                     'input_format':fmt,'input_bytes':size,'requested_seconds':seconds,
                     'native_rate':rate,'native_channels':channels,'decoded_frames':frames,
                     'compressed_sha256':hashlib.sha256(raw.read_bytes()).hexdigest(),
                     'native_wav_sha256':hashlib.sha256(native.read_bytes()).hexdigest(),
                     'collection_permission_sha256':hashlib.sha256(synthesis_permission_evidence.strip().encode()).hexdigest(),
                     'training_eligible':False}
        if on_capture is not None:
            from copy import deepcopy
            on_capture(deepcopy(receipt))
        raw.unlink()  # Compressed broadcast no longer needed.
        for block in blocks_from_wav(native,session,core_seconds=core_seconds,context_seconds=context_seconds):
            on_block(block)
            count+=1; core_frames+=block.core_end-block.core_start
            (progress or (lambda m: print(m,file=sys.stderr,flush=True)))(f'gobshite: native audio windows processed: {count}')
    return {'session':session,'source_id':source_id,'capture_started_utc':started,'capture_ended_utc':ended,
            'native_rate':rate,'native_channels':channels,'decoded_frames':frames,'windows':count,
            'core_frames':core_frames,'uncommitted_tail_frames':frames-core_frames,
            'capture_receipt':receipt,'training_eligible':False}


def propose_native(block, turns, quality, *, max_seconds=60., coverage=None, speaker_seconds=None,
                   speaker_cap=600.):
    """Adapt externally qualified source-clock evidence to the existing selector.

    All input intervals are session-relative native frames. We never promote
    ASR-only word hypotheses to independently aligned speaker turns. Require
    complete core ownership, not a trimmed cross-boundary utterance. This
    intentionally sacrifices some recall until cross-core dedup is qualified.
    """
    from dataclasses import replace
    from .synthesis_selection import candidates, select
    if not isinstance(block,Block):
        raise ValueError('Expected native PCM block')
    if block.rate<24000:
        return []  # Preserve low-rate audio for ASR, not the high-bandwidth lane.
    if len(turns)>1000 or len(quality)>20000:
        raise ValueError('Bound native evidence')
    origin=block.start
    local_turns=[replace(t,start=t.start-origin,end=t.end-origin,
                         words=tuple(replace(w,start=w.start-origin,end=w.end-origin) for w in t.words))
                 for t in turns]
    local_quality=[replace(q,start=q.start-origin,end=q.end-origin) for q in quality]
    pool=candidates(block.session,block.rate,block.frames,local_turns,local_quality)
    edge=block.rate//4
    eligible=[]
    for c in pool:
        native=replace(c,start=c.start+origin,end=c.end+origin)
        if (block.core_start<=native.start<native.end<=block.core_end
                and native.start>=block.start+edge and native.end<=block.end-edge):
            eligible.append(native)
    return select(eligible,max_seconds=max_seconds,coverage=coverage,
                  speaker_seconds=speaker_seconds,speaker_cap=speaker_cap)


def candidate_pcm(block, candidate):
    """Return the exact interleaved source PCM for one owned pending candidate."""
    from .synthesis_selection import Candidate
    if (not isinstance(block,Block) or not isinstance(candidate,Candidate)
            or candidate.source!=block.session or candidate.rate!=block.rate
            or not block.core_start<=candidate.start<candidate.end<=block.core_end):
        raise ValueError('Candidate does not belong to this native block core')
    return block.slice(candidate.start,candidate.end)
