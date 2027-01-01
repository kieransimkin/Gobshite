"""Local live broadcast sampling; recording and training permissions are separate."""
from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
from importlib.resources import files
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from .geezer_media import PinnedHTTPS, file_hash, verify_wav
from .regional_sources import source_list
from .dataset import write_jsonl

MAX_CAPTURE_BYTES = 8 * 1024 * 1024
FORMATS = {'audio/mpeg':'mp3', 'audio/mp3':'mp3', 'audio/aac':'aac',
           'audio/aacp':'aac', 'audio/ogg':'ogg', 'application/ogg':'ogg'}


def stations(dialect=None, *, confirmed_studios=False):
    data = source_list(dialect=dialect, kind='radio', evidence='publisher')
    evidence = json.loads(files('gobshite.data').joinpath('radio-studios.json').read_text(encoding='utf-8'))
    if evidence['schema'] != 'gobshite.radio-studios.v1':
        raise ValueError('Unknown local studio catalogue schema')
    studios = evidence['stations']
    rows = [{**r, 'local_studio': studios.get(r['id'])}
            for r in data['sources'] if r['status'] == 'research-lead']
    if confirmed_studios:
        rows = [r for r in rows if r['local_studio'] is not None]
    return sorted(rows, key=lambda r: (r['local_studio'] is None, r['id']))


def utc():
    return datetime.now(timezone.utc).isoformat()


def stream_url(value):
    u = urlsplit(value)
    if (u.scheme != 'https' or not u.hostname or u.username is not None or u.password is not None
            or u.port not in (None,443) or u.fragment or u.query or not u.path
            or any(c.isspace() or ord(c)<32 for c in value)):
        raise ValueError('Use a direct public HTTPS audio stream without credentials, query or redirect')
    return u


def receive(url, target, seconds):
    u = stream_url(url)
    ips = sorted({x[4][0] for x in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
        raise PermissionError('Stream must resolve exclusively to public unicast addresses')
    conn = PinnedHTTPS(u.hostname,ips[0])
    try:
        conn.request('GET',u.path,headers={'Accept':'audio/mpeg,audio/aac,audio/ogg',
                     'Accept-Encoding':'identity','Icy-MetaData':'0','User-Agent':'Gobshite-radio-sampling/1'})
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError('Direct stream unavailable; redirects are not followed')
            kind = response.getheader('Content-Type','').split(';')[0].strip().lower()
            if kind not in FORMATS or response.getheader('Content-Encoding','identity').lower() != 'identity':
                raise ValueError('Expected a direct MP3, AAC or Ogg audio stream, not a playlist or web player')
            if response.getheader('icy-metaint') is not None:
                raise ValueError('Interleaved ICY metadata is not supported')
            started = utc()
            deadline = time.monotonic()+seconds
            size = 0
            with target.open('xb') as out:
                while time.monotonic() < deadline:
                    chunk = response.read1(16384)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_CAPTURE_BYTES:
                        raise ValueError('Radio sample exceeds bounded capture size')
                    out.write(chunk)
            if not size:
                raise ValueError('Stream returned no audio')
            return FORMATS[kind], started, utc(), size
    finally:
        conn.close()


def decode(raw, wav, fmt, seconds, executable):
    # Force an elementary audio demuxer and disallow network protocols.
    try:
        subprocess.run([executable,'-nostdin','-hide_banner','-loglevel','error','-n',
                    '-protocol_whitelist','file,pipe','-f',fmt,'-i',str(raw),
                    '-map','0:a:0','-vn','-sn','-dn','-t',str(seconds),
                    '-ar','16000','-ac','1','-c:a','pcm_s16le','-f','wav',str(wav)],
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                   check=True,timeout=45)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError('Offline radio audio decoding failed') from exc


def capture(source_id, url, output, *, seconds=60, permission_evidence, programme=None,
            receiver=receive, decoder=decode):
    source = next((r for r in stations() if r['id']==source_id),None)
    if source is None:
        raise ValueError('Choose a current publisher-backed radio source ID from radio-sources')
    if type(seconds) is not int or not 10 <= seconds <= 120:
        raise ValueError('Capture duration must be 10–120 seconds')
    if not isinstance(permission_evidence,str) or not 10 <= len(permission_evidence.strip()) <= 2000:
        raise PermissionError('Document actual permission or lawful basis for recording and local retention')
    if programme is not None and (not isinstance(programme,str) or not 1 <= len(programme.strip()) <= 300):
        raise ValueError('Invalid programme label')
    stream_url(url)
    from .media_tools import resolve
    try:
        executable = resolve('ffmpeg')
    except RuntimeError as exc:
        raise FileNotFoundError('Configure GOBSHITE_FFMPEG or install FFmpeg on PATH') from exc
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError('Choose a new capture directory')
    output.parent.mkdir(parents=True,exist_ok=True)
    # Temporary scratch contains only this capture. Publish after WAV validation.
    with tempfile.TemporaryDirectory(prefix='.radio-',dir=output.parent) as scratch:
        raw, wav = Path(scratch)/'stream.raw',Path(scratch)/'sample.wav'
        fmt, started, ended, size = receiver(url,raw,seconds)
        if fmt not in FORMATS.values() or not 0 < size <= MAX_CAPTURE_BYTES:
            raise ValueError('Invalid captured stream')
        decoder(raw,wav,fmt,seconds,executable)
        info = verify_wav(wav)
        duration = info['frames']/info['sample_rate']
        if not 1 <= duration <= seconds+.01:
            raise ValueError('Decoded sample outside requested duration')
        record = {'schema':'gobshite.radio-capture.v1','source_id':source_id,
                  'station':source['name'],'station_reference':source['url'],
                  'candidate_dialects':source['candidate_dialects'],'stream_url':url,
                  'programme':programme,'capture_started_utc':started,'capture_ended_utc':ended,
                  'requested_seconds':seconds,'decoded_seconds':duration,'input_bytes':size,
                  'audio':{'path':'sample.wav','sha256':file_hash(wav),**info},
                  'permission_evidence':permission_evidence.strip(),'review':'pending',
                  'speaker_confirmed':False,'speech_confirmed':False,'training_eligible':False,
                  'next_action':'listen; discard music or unwanted material; review speaker attribution and training rights'}
        output.mkdir(mode=0o700,exist_ok=False)
        # Copy no raw stream data. Keep output private and do not overwrite.
        with wav.open('rb') as src,(output/'sample.wav').open('xb') as dest:
            shutil.copyfileobj(src,dest)
        write_jsonl(output/'receipt.jsonl',[record])
    return {**record,'output':str(output)}
