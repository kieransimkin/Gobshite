"""Audit the retained audio presentation clock, not the YouTube player clock."""
import argparse
import hashlib
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
import zlib

from . import youtube_audio as audio

SCHEMA='gobshite.youtube-audio-presentation-map.v1'
MAX_LOG=128*1024**2
MAX_SEGMENTS=8192
FRAME=re.compile(r'\bn:(\d+) pts:(-?\d+) pts_time:\S+ fmt:s16 channels:(\d+) chlayout:.*? rate:(\d+) nb_samples:(\d+) checksum:([0-9A-F]{8})\b')


def rational(n,rate):
    f=Fraction(n,rate)
    return {'numerator':f.numerator,'denominator':f.denominator}


def map_frames(log,wav,receipt,guard=lambda:None):
    """Match each decoded filter frame to its exact retained PCM slice."""
    rate,channels,total=(receipt[k] for k in ('sample_rate','channels','frames'))
    if sys.byteorder!='little' or not 24000<=rate<=96000 or channels not in (1,2):
        raise ValueError('Unsupported native PCM format')
    cursor=0
    count=0
    segments=[]
    retained=hashlib.sha256()
    with wave.open(str(wav),'rb') as stream, log.open('r',encoding='utf-8',errors='replace') as lines:
        if (stream.getframerate(),stream.getnchannels(),stream.getnframes(),stream.getsampwidth(),stream.getcomptype())!=(rate,channels,total,2,'NONE'):
            raise ValueError('Retained WAV format changed')
        for line in lines:
            if 'Parsed_ashowinfo_' not in line or ' n:' not in line:
                continue
            match=FRAME.search(line)
            if not match:
                raise ValueError('Missing or unsupported decoded frame PTS')
            index,pts,ch,sr,n=map(int,match.groups()[:5])
            if (index!=count or ch!=channels or sr!=rate or not 0<n<=rate*2
                    or not cursor+n<=total or abs(pts)>rate*86400):
                raise ValueError('Invalid decoded frame clock')
            raw=stream.readframes(n)
            if len(raw)!=n*channels*2 or zlib.adler32(raw,0)!=int(match[6],16):
                raise ValueError('Decoded frame differs from retained PCM')
            retained.update(raw)
            if count%1024==0:
                guard()
            if segments and pts==segments[-1]['pts_start']+cursor-segments[-1]['pcm_start']:
                segments[-1]['pcm_end']=cursor+n
            else:
                if len(segments)>=MAX_SEGMENTS:
                    raise ValueError('Presentation discontinuity inventory exceeds bound')
                segments.append({'pcm_start':cursor,'pcm_end':cursor+n,'pts_start':pts})
            cursor+=n
            count+=1
    if cursor!=total or not count:
        raise ValueError('Decoded frame inventory does not cover retained PCM')
    if retained.hexdigest()!=receipt['pcm_sha256']:
        raise ValueError('Retained PCM SHA-256 differs')
    return segments,count


def decode_map(source,wav,receipt,scratch,guard=lambda:None,*,executable=None):
    """Re-decode locally, verify full SHA-256 and each frame checksum."""
    exe=executable or shutil.which('ffmpeg')
    if not exe:
        raise RuntimeError('FFmpeg required for presentation audit')
    exe=Path(exe).resolve()
    tool_pin=audio.file_sha(exe)
    expected=receipt.get('tool_launcher_sha256s',{}).get('ffmpeg')
    if expected is not None and expected!=tool_pin:
        raise ValueError('FFmpeg launcher differs from acquisition')
    with tempfile.TemporaryDirectory(prefix='.presentation-',dir=scratch) as name:
        root=Path(name)
        log=root/'frames.log'; digest=root/'pcm.hash'
        argv=[str(exe),'-nostdin','-hide_banner','-nostats','-v','info','-xerror','-copyts',
              '-i',str(source),'-map','0:a:0','-af','aformat=sample_fmts=s16,asettb=expr=1/sr,ashowinfo',
              '-c:a','pcm_s16le','-f','hash','-hash','sha256','-']
        guard()
        with log.open('xb') as err,digest.open('xb') as out, subprocess.Popen(
                argv,cwd=root,stdin=subprocess.DEVNULL,stdout=out,stderr=err) as child:
            deadline=time.monotonic()+600
            try:
                while True:
                    guard()
                    if log.stat().st_size>MAX_LOG or digest.stat().st_size>256:
                        raise ValueError('Presentation audit scratch limit exceeded')
                    code=child.poll()
                    if code is not None:
                        if code:
                            raise RuntimeError('Local presentation decode failed')
                        break
                    if time.monotonic()>=deadline:
                        raise TimeoutError('Presentation decode deadline exceeded')
                    time.sleep(.1)
            finally:
                if child.poll() is None:
                    child.kill();child.wait()
        if digest.read_text(encoding='ascii').strip()!='SHA256='+receipt['pcm_sha256']:
            raise ValueError('Presentation decode PCM SHA-256 differs')
        segments,count=map_frames(log,wav,receipt,guard)
        guard()
        if audio.file_sha(exe)!=tool_pin:
            raise ValueError('FFmpeg launcher changed during audit')
        return {'schema':SCHEMA,'receipt_sha256':audio.digest(receipt),
                'pcm_sha256':receipt['pcm_sha256'],'sample_rate':receipt['sample_rate'],
                'frames':receipt['frames'],'decoded_frame_count':count,'segments':segments,
                'ffmpeg_launcher_sha256':tool_pin,
                'clock':'local-ffmpeg-decoded-audio-pts','time_base':rational(1,receipt['sample_rate']),
                'original_video_playback_alignment_verified':False,'training_authorized':False}


def project(report,receipt,frames,*,report_pin):
    """Return separate ranges across discontinuities; never bridge a PTS gap."""
    rate,total=receipt['sample_rate'],receipt['frames']
    if (audio.digest(report)!=report_pin or report.get('schema')!=SCHEMA
            or report.get('receipt_sha256')!=audio.digest(receipt)
            or report.get('pcm_sha256')!=receipt['pcm_sha256']
            or report.get('sample_rate')!=rate or report.get('frames')!=total
            or report.get('clock')!='local-ffmpeg-decoded-audio-pts'
            or report.get('time_base')!=rational(1,rate)
            or report.get('original_video_playback_alignment_verified') is not False
            or report.get('training_authorized') is not False
            or not isinstance(frames,list) or len(frames)!=2
            or any(type(x) is not int for x in frames) or not 0<=frames[0]<frames[1]<=total):
        raise ValueError('Require pinned presentation map and valid PCM range')
    segments=report['segments']
    if not isinstance(segments,list) or not 1<=len(segments)<=MAX_SEGMENTS:
        raise ValueError('Invalid presentation segments')
    cursor=0
    ranges=[]
    for row in segments:
        a,b,pts=(row[k] for k in ('pcm_start','pcm_end','pts_start'))
        if any(type(x) is not int for x in (a,b,pts)) or not cursor==a<b<=total or abs(pts)>rate*86400:
            raise ValueError('Invalid presentation partition')
        cursor=b
        lo,hi=max(a,frames[0]),min(b,frames[1])
        if lo<hi:
            ranges.append({'native_frames':[lo,hi],'pts_start':rational(pts+lo-a,rate),
                           'pts_end_exclusive':rational(pts+hi-a,rate)})
    if cursor!=total:
        raise ValueError('Incomplete presentation partition')
    return {'presentation_map_sha256':report_pin,'native_frames':frames,'ranges':ranges,
            'crosses_discontinuity':len(ranges)>1,'original_video_playback_alignment_verified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('directory','plan','scratch','output'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('receipt','plan'):
        p.add_argument('--'+name+'-sha256',required=True)
    a=p.parse_args()
    from .youtube_stemlab import checked_bundle
    from .youtube_collection import canonical,overlap
    directory=canonical(a.directory,directory=True)
    plan=canonical(a.plan)
    scratch=canonical(a.scratch,directory=True)
    output=a.output
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or not output.parent.is_dir() or overlap(output,scratch)
            or any(overlap(x,y) for x in (output,scratch) for y in (directory,plan))):
        raise ValueError('Require separate private audit output and scratch')
    from .youtube_corpus_review import private_destination
    private_destination(directory.parent,output)
    private_destination(directory.parent,scratch)
    receipt,wav=checked_bundle(directory,receipt_pin=a.receipt_sha256,plan_path=plan,plan_pin=a.plan_sha256)
    def guard():
        audio.plan(plan,a.plan_sha256)
    report=decode_map(directory/receipt['source_file'],wav,receipt,scratch,guard)
    checked_bundle(directory,receipt_pin=a.receipt_sha256,plan_path=plan,plan_pin=a.plan_sha256)
    from .dataset import write_jsonl
    write_jsonl(output,[report])
    print(json.dumps({'presentation_map_sha256':audio.digest(report),'segments':len(report['segments']),
                      'original_video_playback_alignment_verified':False}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
