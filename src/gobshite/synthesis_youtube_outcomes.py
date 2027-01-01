"""Private aggregate publisher outcomes from currently approved research clips."""
import math
import re

from . import synthesis_speech_metrics as metrics

CHANNEL=re.compile(r'UC[A-Za-z0-9_-]{22}')
VIDEO=re.compile(r'[A-Za-z0-9_-]{11}')
SCHEMA='gobshite.youtube-publisher-outcomes.v1'
MAX_CHANNELS=1000


def publisher(record):
    """Require matching acquisition metadata and exact YouTube origin."""
    context=record['context']
    origin=context['origin']
    source=origin['source_id']
    channel=origin['publisher']
    if (origin['source_kind']!='interview' or not source.startswith('youtube-')
            or not VIDEO.fullmatch(source[8:]) or not CHANNEL.fullmatch(channel)
            or origin['reference']!='https://youtu.be/'+source[8:]):
        return None
    claims=[c for c in context['claims'] if c['field']=='video-metadata'
            and c['status']=='publisher-reported' and c['interval'] is None
            and c['evidence']['sha256']==origin['capture_receipt_sha256']]
    if len(claims)!=1 or not isinstance(claims[0]['value'],dict):
        return None
    video=claims[0]['value']
    return channel if video.get('id')==source[8:] and video.get('channel_id')==channel else None


class Outcomes:
    def __init__(self):
        self.channels={}
        self.missing=0
        self.overflow=False

    def add(self,item):
        if 'youtube_publisher' not in item:
            self.missing+=1
            return
        channel=item['youtube_publisher']
        if channel is None:
            return
        if not CHANNEL.fullmatch(channel):
            raise ValueError('Invalid indexed publisher')
        if channel not in self.channels and len(self.channels)>=MAX_CHANNELS:
            self.overflow=True
            return
        seconds=item['seconds']
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<seconds<=60:
            raise ValueError('Invalid indexed duration')
        bucket=self.channels.setdefault(channel,{}).setdefault(item['region'],{
            'approved_clips':0,'approved_seconds':0.,'quality_seconds':0.,
            'speech_quality_ge_08_seconds':0.})
        bucket['approved_clips']+=1
        bucket['approved_seconds']+=seconds
        m=metrics.Metrics()
        m.add(item.get('speech_metrics'),seconds)
        quality=m.report()
        bucket['quality_seconds']+=quality['quality_seconds']
        bucket['speech_quality_ge_08_seconds']+=sum(
            quality['quality_histograms']['speech_quality']['seconds'][2:])

    def report(self):
        return {'schema':SCHEMA,'complete':not self.missing and not self.overflow,
                'unenriched_approved_rows':self.missing,'channel_limit_exceeded':self.overflow,
                'channels':{} if self.overflow else self.channels,'training_authorized':False}
