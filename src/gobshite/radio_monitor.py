"""Continuous, bounded local radio listener. Only scorer-selected windows persist."""
from __future__ import annotations

from contextlib import contextmanager
import ipaddress
import json
import math
from pathlib import Path
from queue import Queue, Full, Empty
import shutil
import socket
import subprocess
import tempfile
from threading import Event, Thread
import time
from uuid import uuid4
import wave

from .dataset import write_jsonl
from .geezer_media import PinnedHTTPS, file_hash
from .radio_capture import FORMATS, stations, stream_url, utc
from .style import DIALECTS

RATE=16000
MAX_SCORE_BYTES=16384


@contextmanager
def open_stream(url):
    u=stream_url(url)
    ips=sorted({x[4][0] for x in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
        raise PermissionError('Stream must resolve exclusively to public unicast addresses')
    conn=PinnedHTTPS(u.hostname,ips[0])
    try:
        conn.request('GET',u.path,headers={'Accept':'audio/mpeg,audio/aac,audio/ogg',
             'Accept-Encoding':'identity','Icy-MetaData':'0','User-Agent':'Gobshite-radio-monitor/1'})
        with conn.getresponse() as response:
            fmt=FORMATS.get(response.getheader('Content-Type','').split(';')[0].strip().lower())
            if (response.status!=200 or fmt is None or response.getheader('icy-metaint') is not None
                    or response.getheader('Content-Encoding','identity').lower()!='identity'):
                raise ValueError('Expected a direct supported audio stream')
            yield response,fmt
    finally:
        conn.close()


def validate_score(score,dialect):
    if not isinstance(score,dict) or set(score)!={'dialect','speech_score','accent_score','model_id','model_revision'}:
        raise ValueError('Invalid local scorer receipt')
    if score['dialect']!=dialect:
        raise ValueError('Scorer returned a different dialect target')
    for key in ('speech_score','accent_score'):
        v=score[key]
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1:
            raise ValueError('Invalid scorer probability')
    for key in ('model_id','model_revision'):
        if not isinstance(score[key],str) or not 1<=len(score[key])<=200:
            raise ValueError('Scorer model provenance required')
    return score


def score_window(executable,wav,dialect,scratch):
    # Explicit operator-installed local executable; never invoke a shell or
    # pass a stream URL, credentials, or speaker identity to it.
    result=scratch/'score.json'
    with result.open('xb') as out:
        subprocess.run([str(executable),str(wav),dialect],stdout=out,
                       stderr=subprocess.DEVNULL,check=True,timeout=30)
    with result.open('rb') as f:
        raw=f.read(MAX_SCORE_BYTES+1)
    if len(raw)>MAX_SCORE_BYTES:
        raise ValueError('Scorer output exceeds limit')
    return validate_score(json.loads(raw),dialect)


def keep_window(pcm,output,source,dialect,scorer,permission,production,
                speech_threshold,accent_threshold,max_clips,received_utc,url,qualification_sha256=None):
    # Scratch is discarded regardless of the score. No raw broadcast archive.
    with tempfile.TemporaryDirectory(prefix='.window-',dir=output) as tmp:
        scratch=Path(tmp)
        wav=scratch/'sample.wav'
        with wave.open(str(wav),'wb') as out:
            out.setparams((1,2,RATE,0,'NONE','not compressed'))
            out.writeframes(pcm)
        score=(validate_score(scorer.score(wav,dialect),dialect) if hasattr(scorer,'score')
               else score_window(scorer,wav,dialect,scratch))
        if score['speech_score']<speech_threshold or score['accent_score']<accent_threshold:
            return False
        if sum(1 for p in output.glob('clip-*') if p.is_dir())>=max_clips:
            return False
        dest=output/('clip-'+uuid4().hex)
        dest.mkdir(mode=0o700)
        shutil.copyfile(wav,dest/'sample.wav')
        write_jsonl(dest/'receipt.jsonl',[{
            'schema':'gobshite.radio-monitor.v1','source_id':source['id'],'station':source['name'],
            'source_reference':source['url'],'local_studio':source['local_studio'],'stream_url':url,'target_dialect':dialect,
            'received_utc':received_utc,'timestamp_note':'Local decode receipt time, not exact on-air time',
            'audio':{'path':'sample.wav','sha256':file_hash(dest/'sample.wav'),
                     'sample_rate':RATE,'frames':len(pcm)//2,'channels':1},
            'scores':score,'qualification_sha256':qualification_sha256,'thresholds':{'speech':speech_threshold,'accent':accent_threshold},
            'permission_evidence':permission,'local_production_evidence':production,
            'review':'pending','speaker_confirmed':False,'training_eligible':False}])
        return True


def monitor(source_id,url,output,*,dialect,scorer=None,permission_evidence,local_production_evidence,
            seconds=30,speech_threshold=.9,accent_threshold=.85,max_clips=100,
            acoustic_config=None,qualification=None,device='cpu'):
    source=next((r for r in stations(dialect,confirmed_studios=True) if r['id']==source_id),None)
    if source is None or dialect not in DIALECTS:
        raise ValueError('Choose a documented local studio station for the requested dialect target')
    if type(seconds) is not int or not 10<=seconds<=120 or type(max_clips) is not int or not 1<=max_clips<=1000:
        raise ValueError('Invalid monitoring window or retained clip cap')
    for t in (speech_threshold,accent_threshold):
        if not math.isfinite(t) or not 0<t<=1:
            raise ValueError('Thresholds must be greater than zero and at most one')
    for evidence in (permission_evidence,local_production_evidence):
        if not isinstance(evidence,str) or not 10<=len(evidence.strip())<=2000:
            raise PermissionError('Actual local production and capture/retention evidence required')
    stream_url(url)
    qualification_sha256=None
    if acoustic_config is not None:
        if scorer is not None or qualification is None:
            raise ValueError('Built-in acoustic scoring requires a matching qualification receipt')
        from .radio_acoustic import AcousticScorer
        from .radio_qualification import check_qualification
        scorer=AcousticScorer(acoustic_config,device=device)
        qualification_sha256=check_qualification(qualification,scorer,dialect,speech_threshold,accent_threshold)
    else:
        if scorer is None or qualification is not None:
            raise ValueError('Specify an external scorer or a qualified local acoustic configuration')
        scorer=Path(scorer)
        if not scorer.is_absolute() or not scorer.is_file():
            raise ValueError('Supply an explicit installed local scoring executable')
    ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:
        raise FileNotFoundError('FFmpeg must be installed')
    output=Path(output).resolve()
    output.mkdir(parents=True,mode=0o700,exist_ok=False)
    pending=Queue(maxsize=2)
    stop=Event()
    counters={'windows':0,'dropped':0,'retained':0,'scorer_failures':0,'reconnects':0}
    def consume():
        while not stop.is_set():
            try:
                pcm,stamp=pending.get(timeout=.5)
            except Empty:
                continue
            try:
                if keep_window(pcm,output,source,dialect,scorer,permission_evidence,
                               local_production_evidence,speech_threshold,accent_threshold,
                               max_clips,stamp,url,qualification_sha256):
                    counters['retained']+=1
            except Exception:
                counters['scorer_failures']+=1
                # Fail closed on scorer errors instead of retaining unclassified audio.
                stop.set()
            finally:
                pending.task_done()
    worker=Thread(target=consume,daemon=True)
    worker.start()
    backoff=2
    size=seconds*RATE*2
    try:
        while not stop.is_set() and counters['retained']<max_clips:
            try:
                with open_stream(url) as (response,fmt):
                    proc=subprocess.Popen([ffmpeg,'-nostdin','-hide_banner','-loglevel','error',
                         '-protocol_whitelist','file,pipe','-f',fmt,'-i','pipe:0','-map','0:a:0',
                         '-vn','-sn','-dn','-ar',str(RATE),'-ac','1','-f','s16le','pipe:1'],
                         stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                    def pump():
                        try:
                            while not stop.is_set():
                                chunk=response.read1(16384)
                                if not chunk:
                                    break
                                proc.stdin.write(chunk)
                        except (OSError,ValueError):
                            pass
                        finally:
                            try:
                                proc.stdin.close()
                            except OSError:
                                pass
                    writer=Thread(target=pump,daemon=True)
                    writer.start()
                    try:
                        while not stop.is_set() and counters['retained']<max_clips:
                            pcm=proc.stdout.read(size)
                            if len(pcm)!=size:
                                break
                            counters['windows']+=1
                            backoff=2
                            try:
                                pending.put_nowait((pcm,utc()))
                            except Full:
                                counters['dropped']+=1
                            print(json.dumps(counters),flush=True)
                    finally:
                        proc.kill()
                        proc.wait(timeout=10)
                        response.close()
                        writer.join(timeout=12)
                        proc.stdout.close()
                        if writer.is_alive():
                            raise RuntimeError('Radio stream worker did not terminate')
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                counters['reconnects']+=1
            if stop.is_set() or counters['retained']>=max_clips:
                break
            stop.wait(backoff)
            backoff=min(120,backoff*2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join(timeout=35)
        write_jsonl(output/'monitor-summary.jsonl',[{**counters,'training_pairs_created':0,
                     'qualification_sha256':qualification_sha256,
                     'status':'scorer-failed' if counters['scorer_failures'] else 'stopped'}])
    return counters
