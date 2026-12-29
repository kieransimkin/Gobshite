"""Attribute current approved clip seconds to exact successful capture runs."""
from datetime import datetime

from . import synthesis_qualification as q
from . import synthesis_yield_history as history


def attribution(record):
    """Only scheduled transfers with original capture provenance are attributable."""
    discovery=record.get('discovery')
    scheduled=record.get('scheduled_analysis')
    if discovery is None or scheduled is None:
        return None
    capture=discovery['capture']
    origin=record['context']['origin']
    grant=q.sha(discovery['collection_permission_sha256'])
    if (capture['collection_permission_sha256']!=grant
            or q.digest(capture)!=origin['capture_receipt_sha256']
            or capture['source_id']!=origin['source_id']
            or capture['training_eligible'] is not False):
        raise ValueError('Approved source attribution differs from capture receipt')
    stamp=datetime.fromisoformat(capture['received_utc'])
    if stamp.tzinfo is None:
        raise ValueError('Capture receipt must be timezone-aware')
    return {'collection_permission_sha256':grant,
            'analysis_policy_sha256':q.sha(scheduled['analysis_policy_sha256']),
            'received_epoch':stamp.timestamp()}


class Outcomes:
    """Match receipt time to a unique successful run of the same pinned source."""
    def __init__(self, sources, now):
        self.now=now
        self.sources={}
        for slot, source in sources.items():
            identity=(q.sha(source['policy']),q.sha(source['grant']))
            if identity in self.sources:
                raise ValueError('Duplicate source outcome identity')
            runs=[r for r in history.validate(source['history'])
                  if now-history.MAX_AGE<=r['finished_epoch']<=now]
            self.sources[identity]=(slot,source['region'],runs,[0.]*len(runs))

    def add(self, item):
        a=item.get('attribution')
        if a is None:
            return
        source=self.sources.get((a['analysis_policy_sha256'],a['collection_permission_sha256']))
        if source is None:
            return
        _,region,runs,seconds=source
        if item['region']!=region:
            return
        matches=[i for i,r in enumerate(runs)
                 if r['started_epoch']<=a['received_epoch']<=r['finished_epoch']]
        if len(matches)==1:
            seconds[matches[0]]+=item['seconds']

    def report(self):
        output={}
        for slot,_,runs,seconds in self.sources.values():
            weighted=total=accepted=0.
            matched=0
            bucket=int(self.now//history.BUCKET_SECONDS)%6
            for run,raw in zip(runs,seconds):
                exposure=run['screened_seconds']
                # A capture receipt can cover multiple distinct approved
                # utterances. Bound credit to the screened run duration.
                approved=min(exposure,raw)
                w=2**(-(self.now-run['finished_epoch'])/history.HALF_LIFE)
                if int(run['started_epoch']//history.BUCKET_SECONDS)%6==bucket:
                    w*=2
                total+=w*exposure
                weighted+=w*approved
                accepted+=approved
                matched+=int(approved>0)
            if matched:
                output[slot]={'matched_runs':matched,'observed_approved_seconds':accepted,
                              'historical_runs':len(runs),
                              'confirmed_fraction':weighted/(total+30.)}
        return output
