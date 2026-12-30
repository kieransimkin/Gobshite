"""Exact decoded source-clock ranges; YouTube playback alignment is unverified."""
from fractions import Fraction
import re

from . import youtube_audio as audio


def encoded_timing(probe):
    """Keep only bounded FFprobe timing values, never signed URLs or tags."""
    out={}
    for name,source,keys in (
            ('stream',probe['streams'][0],('time_base','start_pts','start_time','duration_ts','duration')),
            ('container',probe.get('format',{}),('start_time','duration'))):
        values={}
        for key in keys:
            value=source.get(key)
            if value is None or value=='N/A':
                values[key]=None
                continue
            if key in ('start_pts','duration_ts'):
                if type(value) is not int or abs(value)>2**63-1 or (key=='duration_ts' and value<0):
                    raise ValueError('Invalid encoded stream timing integer')
            elif key=='time_base':
                if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,11}/[1-9][0-9]{0,11}',value):
                    raise ValueError('Invalid encoded stream time base')
            elif (not isinstance(value,str) or not re.fullmatch(r'-?[0-9]{1,12}(?:\.[0-9]{1,12})?',value)
                  or (key=='duration' and Fraction(value)<0)):
                raise ValueError('Invalid encoded timing decimal')
            values[key]=value
        out[name]=values
    return out


def position(receipt,frames):
    """Rational seconds are exact on the decoded WAV clock, not video PTS."""
    rate,total=receipt['sample_rate'],receipt['frames']
    video=receipt['video']['id']
    if (type(rate) is not int or not 24000<=rate<=96000
            or type(total) is not int or not 0<total<=rate*3600
            or not isinstance(video,str) or not audio.VIDEO.fullmatch(video)
            or not isinstance(frames,list) or len(frames)!=2
            or any(type(x) is not int for x in frames)
            or not 0<=frames[0]<frames[1]<=total):
        raise ValueError('Invalid native video clip boundaries')
    a,b=frames
    def rational(n):
        f=Fraction(n,rate)
        return {'numerator':f.numerator,'denominator':f.denominator}
    return {'schema':'gobshite.youtube-source-position.v1',
            'clock':'decoded-full-audio-pcm','sample_rate':rate,'native_frames':[a,b],
            'start_seconds':rational(a),'end_seconds':rational(b),
            'start_ms_floor':a*1000//rate,'end_ms_ceil':(b*1000+rate-1)//rate,
            'original_video_playback_alignment_verified':False,
            'original_video_offset_seconds':None,
            'approximate_seek_url':f'https://youtu.be/{video}?t={a//rate}',
            'encoded_audio_timing':receipt.get('encoded_audio_timing')}
