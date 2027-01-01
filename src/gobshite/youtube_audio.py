"""Host-local, explicitly permitted YouTube audio acquisition with yt-dlp.

No REST URL fetcher, credentials, browser cookies, playlists or training.
Keep original encoded audio and bounded native-rate PCM16 in a private bundle.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import threading
import wave

SCHEMA='gobshite.youtube-audio-plan.v1'
RECEIPT='gobshite.youtube-audio-receipt.v1'
MAX_SOURCE=128*1024**2
MAX_WAV=1024**3
MAX_JSON=8*1024**2
VIDEO=re.compile(r'[A-Za-z0-9_-]{11}')
CHANNEL=re.compile(r'UC[A-Za-z0-9_-]{22}')
HEX=re.compile(r'[0-9a-f]{64}')


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,
                                    separators=(',',':'),allow_nan=False).encode()).hexdigest()


def file_sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def load_json(path, limit=MAX_JSON):
    if path.is_symlink() or not path.is_file() or path.resolve()!=path:
        raise ValueError('Require canonical local JSON file')
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    if len(raw)>limit:
        raise ValueError('JSON byte limit exceeded')
    def unique(pairs):
        obj=dict(pairs)
        if len(obj)!=len(pairs):
            raise ValueError('Repeated JSON key')
        return obj
    return json.loads(raw,object_pairs_hook=unique)


def plan(path, pin):
    obj=load_json(path,64*1024)
    keys={'schema','video_id','channel_id','access_evidence_sha256','expires_utc',
          'max_duration_seconds','max_encoded_bytes','allow_download'}
    if (not isinstance(obj,dict) or set(obj)!=keys or obj['schema']!=SCHEMA
            or not HEX.fullmatch(pin) or digest(obj)!=pin
            or not VIDEO.fullmatch(obj['video_id']) or not CHANNEL.fullmatch(obj['channel_id'])
            or not HEX.fullmatch(obj['access_evidence_sha256'])
            or obj['allow_download'] is not True
            or type(obj['max_duration_seconds']) is not int
            or not 3<=obj['max_duration_seconds']<=3600
            or type(obj['max_encoded_bytes']) is not int
            or not 1024<=obj['max_encoded_bytes']<=MAX_SOURCE):
        raise ValueError('Require exact pinned, permitted single-video plan')
    expiry=datetime.fromisoformat(obj['expires_utc'].replace('Z','+00:00'))
    if expiry.tzinfo is None or expiry<=datetime.now(timezone.utc):
        raise PermissionError('YouTube acquisition permission expired')
    return obj


def metadata(doc,p):
    """Select only publication facts, not comments, credentials or media URLs."""
    if (not isinstance(doc,dict) or doc.get('id')!=p['video_id']
            or doc.get('channel_id')!=p['channel_id']
            or doc.get('availability')!='public' or doc.get('live_status')!='not_live'
            or doc.get('protocol')!='https' or doc.get('vcodec')!='none'
            or doc.get('ext') not in ('webm','m4a')
            or not isinstance(doc.get('acodec'),str) or doc['acodec']=='none'
            or type(doc.get('duration')) not in (int,float)
            or not 3<=doc['duration']<=p['max_duration_seconds']
            or not isinstance(doc.get('title'),str) or not 1<=len(doc['title'])<=500
            or not isinstance(doc.get('format_id'),str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,30}',doc['format_id'])):
        raise ValueError('Video metadata does not match the approved public audio selection')
    return {k:doc.get(k) for k in ('id','channel_id','title','duration','format_id','ext','acodec','upload_date')}


class ToolFailure(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def classify_stderr(raw):
    # Return only allowlisted classes, never raw tool output, URLs or secrets.
    raw = raw.lower()
    for status in (429,503):
        if re.search(rb'(?:http(?: error)?|status(?: code)?)[: ]+'+str(status).encode()+rb'\b',raw):
            return 'http-'+str(status)
    if b'sign in' in raw or b'login required' in raw:
        return 'authentication-required'
    if b'certificate verify' in raw:
        return 'tls-validation'
    if b'getaddrinfo' in raw or b'name or service not known' in raw:
        return 'dns-failure'
    return 'tool-failed'


def run(argv, directory, *, guard, budget, stdout=None, timeout=600):
    """Bound owned subprocess lifetime and check scratch growth periodically.

    The polling budget is a soft in-flight limit; final byte checks are strict.
    No raw downloader error or signed URL is printed.
    """
    guard()
    target=stdout.open('xb') if stdout is not None else None
    try:
        with subprocess.Popen(argv,cwd=directory,stdin=subprocess.DEVNULL,
                              stdout=target or subprocess.DEVNULL,
                              stderr=subprocess.PIPE) as child:
            captured = bytearray()
            def drain():
                while chunk := child.stderr.read(4096):
                    room = 65536-len(captured)
                    if room>0:
                        captured.extend(chunk[:room])
            reader = threading.Thread(target=drain,daemon=True)
            reader.start()
            deadline=time.monotonic()+timeout
            try:
                while True:
                    guard()
                    used=0
                    for f in directory.iterdir():
                        if f.is_symlink() or not f.is_file():
                            raise ValueError('Unexpected downloader output')
                        used+=f.stat().st_size
                    if used>budget:
                        raise ValueError('Acquisition scratch budget exceeded')
                    code=child.poll()
                    if code is not None:
                        if code:
                            reader.join(timeout=2)
                            raise ToolFailure(classify_stderr(bytes(captured)))
                        break
                    if time.monotonic()>=deadline:
                        raise TimeoutError('Local acquisition deadline exceeded')
                    time.sleep(.2)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                reader.join(timeout=2)
    finally:
        if target is not None:
            target.close()


def tool(name):
    from .media_tools import resolve
    return resolve(name)


def command(executable,p):
    return [executable,'--ignore-config','--no-plugin-dirs','--no-remote-components',
            '--no-cookies','--no-cookies-from-browser','--no-netrc','--no-cache-dir',
            '--no-playlist','--no-write-comments','--no-progress','--no-overwrites',
            '--proxy','','--socket-timeout','15','--retries','1','--fragment-retries','0',
            '--max-filesize',str(p['max_encoded_bytes']),
            '--match-filters',f"channel_id = {p['channel_id']} & availability = public & live_status = not_live & duration <= {p['max_duration_seconds']}"]


def acquire(plan_path,output,*,plan_pin,runner=run,resolve_tool=tool,stopping=lambda:False,auditor=None):
    plan_path,output=Path(plan_path),Path(output)
    p=plan(plan_path,plan_pin)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()
            or plan_path.is_relative_to(output)):
        raise ValueError('Require new canonical private output directory')
    def guard():
        if stopping():
            raise InterruptedError('YouTube acquisition stopping')
        plan(plan_path,plan_pin)
    yt,probe,ffmpeg=(resolve_tool(n) for n in ('yt-dlp','ffprobe','ffmpeg'))
    url='https://www.youtube.com/watch?v='+p['video_id']
    output.mkdir(mode=0o700)
    try:
        base=command(yt,p)
        pre=output/'preflight.json'
        runner(base+['--format','bestaudio[protocol=https]','--skip-download',
                     '--dump-single-json','--',url],output,guard=guard,budget=MAX_JSON,
               stdout=pre,timeout=120)
        selected=metadata(load_json(pre),p)
        pre.unlink()
        runner(base+['--format',selected['format_id']+'[protocol=https]',
                     '--write-info-json','--no-simulate','--fixup','never',
                     '--output','source.%(ext)s','--',url],output,guard=guard,
               budget=p['max_encoded_bytes']+MAX_JSON)
        info=output/'source.info.json'
        actual=metadata(load_json(info),p)
        if actual!=selected:
            raise ValueError('Video metadata changed after preflight')
        info.unlink()
        source=output/('source.'+actual['ext'])
        if {f.name for f in output.iterdir()}!={source.name} or source.is_symlink():
            raise ValueError('Unexpected encoded audio inventory')
        size=source.stat().st_size
        if not 0<size<=p['max_encoded_bytes']:
            raise ValueError('Encoded audio exceeds approved byte bound')
        probe_json=output/'probe.json'
        runner([probe,'-v','error','-show_entries','stream=codec_type,sample_rate,channels,time_base,start_pts,start_time,duration_ts,duration:format=start_time,duration',
                '-of','json',str(source)],output,guard=guard,budget=size+MAX_JSON,
               stdout=probe_json,timeout=60)
        probed=load_json(probe_json)
        streams=probed['streams']
        probe_json.unlink()
        if len(streams)!=1 or streams[0].get('codec_type')!='audio':
            raise ValueError('Require one native audio stream')
        from .youtube_source_clock import encoded_timing
        timing=encoded_timing(probed)
        rate=int(streams[0]['sample_rate'])
        channels=streams[0]['channels']
        if not 24000<=rate<=96000 or type(channels) is not int or channels not in (1,2):
            raise ValueError('Native audio outside synthesis discovery policy')
        wav=output/'source.wav'
        runner([ffmpeg,'-nostdin','-v','error','-xerror','-n','-i',str(source),
                '-map','0:a:0','-c:a','pcm_s16le',str(wav)],output,guard=guard,
               budget=size+MAX_WAV,timeout=600)
        if wav.is_symlink() or not 44<wav.stat().st_size<=MAX_WAV:
            raise ValueError('Invalid decoded WAV size')
        with wave.open(str(wav),'rb') as stream:
            frames=stream.getnframes()
            if ((stream.getframerate(),stream.getnchannels(),stream.getsampwidth())!=(rate,channels,2)
                    or stream.getcomptype()!='NONE' or not 3<=frames/rate<=p['max_duration_seconds']
                    or abs(frames/rate-actual['duration'])>2):
                raise ValueError('Decoded native format or duration differs')
            pcm=hashlib.sha256()
            pcm_bytes=0
            while chunk:=stream.readframes(65536):
                pcm.update(chunk)
                pcm_bytes+=len(chunk)
            if pcm_bytes!=frames*channels*2:
                raise ValueError('Incomplete decoded PCM')
        guard()
        receipt={'schema':RECEIPT,'plan_sha256':plan_pin,'video':actual,
                 'source_url':url,'source_file':source.name,'source_sha256':file_sha(source),
                 'source_bytes':size,'wav_file':wav.name,'wav_sha256':file_sha(wav),
                 'wav_bytes':wav.stat().st_size,'pcm_sha256':pcm.hexdigest(),
                 'sample_rate':rate,'channels':channels,'frames':frames,
                 'encoded_audio_timing':timing,
                 'received_utc':datetime.now(timezone.utc).isoformat(),
                 'tool_launcher_sha256s':{name:file_sha(Path(path)) for name,path in
                     (('yt-dlp',yt),('ffprobe',probe),('ffmpeg',ffmpeg))},
                 'review_required':True,'training_authorized':False}
        from . import youtube_presentation_clock as presentation
        from .youtube_source_clock import audit_projection
        if auditor is None:
            auditor=presentation.decode_map
        guard()
        try:
            report=auditor(source,wav,receipt,output,guard,executable=ffmpeg)
        except (PermissionError,InterruptedError):
            raise
        except (ValueError,RuntimeError,TimeoutError,OSError) as exc:
            guard()
            reason=type(exc).__name__
            if reason not in ('ValueError','RuntimeError','TimeoutError','OSError'):
                reason='OSError' if isinstance(exc,OSError) else 'ValueError'
            receipt['presentation_audit']={'status':'unavailable','reason':reason,
                                           'receipt_sha256':digest(receipt)}
        else:
            receipt['presentation_audit']={'status':'verified-local','report':report,
                                           'report_sha256':digest(report)}
        audit_projection(receipt,[0,frames])
        if file_sha(source)!=receipt['source_sha256'] or file_sha(wav)!=receipt['wav_sha256']:
            raise ValueError('Acquisition media changed during presentation audit')
        guard()
        with (output/'receipt.json').open('x',encoding='utf-8') as stream:
            json.dump(receipt,stream,ensure_ascii=False,sort_keys=True,indent=2)
            stream.write('\n')
        return receipt
    except BaseException:
        shutil.rmtree(output)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--plan-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=acquire(args.plan,args.output,plan_pin=args.plan_sha256)
    print(json.dumps({'receipt_sha256':digest(result),'review_required':True}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
