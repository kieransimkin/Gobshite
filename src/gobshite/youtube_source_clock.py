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


MAX_CLIP_RUNS=512


def audit_projection(receipt,frames):
    """Project an embedded audit without circular receipt hashing."""
    if 'presentation_audit' not in receipt:
        return None
    from . import youtube_presentation_clock as audit
    record=receipt['presentation_audit']
    base={k:v for k,v in receipt.items() if k!='presentation_audit'}
    if record.get('status')=='unavailable':
        if set(record)!={'status','reason','receipt_sha256'} or record['receipt_sha256']!=audio.digest(base) or record['reason'] not in ('ValueError','RuntimeError','TimeoutError','OSError'):
            raise ValueError('Invalid unavailable presentation audit')
        return {'status':'unavailable','reason':record['reason']}
    if set(record)!={'status','report','report_sha256'} or record['status']!='verified-local':
        raise ValueError('Invalid presentation audit envelope')
    report=record['report']
    if report.get('ffmpeg_launcher_sha256')!=base['tool_launcher_sha256s']['ffmpeg']:
        raise ValueError('Presentation audit decoder differs')
    projected=audit.project(report,base,frames,report_pin=record['report_sha256'])
    # Compact integer-sample runs fit within the existing context claim cap.
    rows=projected['ranges']
    if len(rows)>MAX_CLIP_RUNS:
        return {'status':'range-limit','map_sha256':record['report_sha256']}
    rate=base['sample_rate']
    runs=[]
    for row in rows:
        pts=row['pts_start']
        start=Fraction(pts['numerator'],pts['denominator'])*rate
        if start.denominator!=1:
            raise ValueError('Presentation position is not on the native sample clock')
        runs.append([*row['native_frames'],start.numerator])
    return {'status':'verified-local','map_sha256':record['report_sha256'],
            'runs':runs,'crosses_discontinuity':len(runs)>1}


def trim_projection(value,previous,frames,rate):
    """Retain exact local presentation runs when reviewed PCM is trimmed."""
    status=value.get('status')
    if status=='unavailable':
        if set(value)!={'status','reason'} or value['reason'] not in ('ValueError','RuntimeError','TimeoutError','OSError'):
            raise ValueError('Invalid unavailable presentation position')
        return value
    if not isinstance(value.get('map_sha256'),str) or not audio.HEX.fullmatch(value['map_sha256']):
        raise ValueError('Invalid presentation map pin')
    if status=='range-limit':
        if set(value)!={'status','map_sha256'}:
            raise ValueError('Invalid range-limit presentation position')
        return value
    if (status!='verified-local' or set(value)!={'status','map_sha256','runs','crosses_discontinuity'}
            or not isinstance(value['runs'],list) or not 1<=len(value['runs'])<=MAX_CLIP_RUNS
            or value['crosses_discontinuity'] is not (len(value['runs'])>1)):
        raise ValueError('Invalid presentation position')
    cursor=previous[0]
    runs=[]
    for row in value['runs']:
        if not isinstance(row,list) or len(row)!=3 or any(type(x) is not int for x in row):
            raise ValueError('Invalid presentation run')
        a,b,pts=row
        if not cursor==a<b<=previous[1] or abs(pts)>rate*86400+rate*3600:
            raise ValueError('Invalid presentation range partition')
        cursor=b
        lo,hi=max(a,frames[0]),min(b,frames[1])
        if lo<hi:
            runs.append([lo,hi,pts+lo-a])
    if cursor!=previous[1] or not runs:
        raise ValueError('Incomplete presentation position')
    return {**value,'runs':runs,'crosses_discontinuity':len(runs)>1}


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
    result={'schema':'gobshite.youtube-source-position.v1',
            'clock':'decoded-full-audio-pcm','sample_rate':rate,'native_frames':[a,b],
            'start_seconds':rational(a),'end_seconds':rational(b),
            'start_ms_floor':a*1000//rate,'end_ms_ceil':(b*1000+rate-1)//rate,
            'original_video_playback_alignment_verified':False,
            'original_video_offset_seconds':None,
            'approximate_seek_url':f'https://youtu.be/{video}?t={a//rate}',
            'encoded_audio_timing':receipt.get('encoded_audio_timing')}
    presentation=audit_projection(receipt,frames)
    if presentation is not None:
        result['local_presentation']=presentation
    return result


def final_clip_context(context,start,end,rate):
    """Keep proposed range and append the exact final retained range."""
    origin=context['origin']
    if not origin['source_id'].startswith('youtube-'):
        return context
    rows=context['claims']
    prior=[r for r in rows if r['field']=='source-position']
    if not prior:
        return context  # legacy records retain their original source context
    lineage=[r for r in rows if r['field']=='capture-lineage']
    if len(prior)!=1 or len(lineage)!=1 or any(r['field']=='final-clip-source-position' for r in rows):
        raise ValueError('Require unique source-clock provenance')
    claim=prior[0]
    previous=claim['value']
    receipt={'video':{'id':origin['source_id'][8:]},'sample_rate':rate,
             'frames':lineage[0]['value']['frames'],'encoded_audio_timing':previous['encoded_audio_timing']}
    a,b=previous['native_frames']
    plain={k:v for k,v in previous.items() if k!='local_presentation'}
    if (plain!=position(receipt,[a,b]) or not a<=start<end<=b
            or claim['evidence']['sha256']!=origin['capture_receipt_sha256']
            or lineage[0]['evidence']['sha256']!=origin['capture_receipt_sha256']):
        raise ValueError('Final clip differs from original source clock')
    final={**claim,'field':'final-clip-source-position','value':position(receipt,[start,end]),
           'evidence':{**claim['evidence'],'reference':'Exact retained native clip clock; approximate video seek'}}
    if 'local_presentation' in previous:
        final['value']['local_presentation']=trim_projection(previous['local_presentation'],[a,b],[start,end],rate)
    return {**context,'claims':[*rows,final]}
