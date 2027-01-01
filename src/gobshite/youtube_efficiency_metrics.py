"""Cohort-based publisher efficiency over verified, nonoverlapping core clocks."""
from collections import defaultdict

SCHEMA='gobshite.youtube-publisher-efficiency.v1'


def union_frames(intervals):
    total=end=0
    for start,stop in sorted(intervals):
        total+=max(0,stop-max(start,end))
        end=max(end,stop)
    return total


def summarize(exposures, clips, *, complete=True):
    """Counts are recorded decisions, not eligibility; durations use current evidence.

    Each clip must match an exact acquisition receipt, video, channel and clock.
    Distinct clips may overlap; count only the union of currently approved frames.
    Unknown approval evidence suppresses duration ratios, not historical decisions.
    """
    by_receipt={}
    channels={}
    intervals=defaultdict(list)
    reviewed_receipts=set()
    unknown=unmatched=0
    for exposure in exposures:
        pin=exposure['receipt_sha256']
        if pin in by_receipt:
            raise ValueError('Duplicate exposure receipt')
        rate,frames=exposure['rate'],exposure['analysed_frames']
        if type(rate) is not int or not 24000<=rate<=96000 or type(frames) is not int or not 0<=frames<=3600*rate:
            raise ValueError('Invalid exposure clock')
        by_receipt[pin]=exposure
        channel=exposure['channel_id']
        row=channels.setdefault(channel,dict(videos=0,reviewed_videos=0,analysed_seconds=0.,pending=0,
            approved=0,rejected=0,inactive_approved=0,unverified_approved=0,
            current_approved_seconds=0.))
        row['videos']+=1
        row['analysed_seconds']+=frames/rate
    for clip in clips:
        pin=clip['receipt_sha256']
        exposure=by_receipt.get(pin)
        if exposure is None:
            unmatched+=1
            continue
        start,end=clip['start'],clip['end']
        if (any(clip[k]!=exposure[k] for k in ('video_id','channel_id','rate'))
                or type(start) is not int or type(end) is not int
                or not 0<=start<end<=exposure['analysed_frames']):
            unmatched+=1
            complete=False
            continue
        row=channels[exposure['channel_id']]
        decision=clip['decision']
        if decision not in ('pending','approved','rejected'):
            raise ValueError('Invalid recorded decision')
        row[decision]+=1
        if decision!='pending' and pin not in reviewed_receipts:
            reviewed_receipts.add(pin)
            row['reviewed_videos']+=1
        if decision=='approved':
            state=clip['approval_state']
            if state=='current':
                intervals[pin].append((start,end))
            elif state=='inactive':
                row['inactive_approved']+=1
            elif state=='unverified':
                row['unverified_approved']+=1
                unknown+=1
            else:
                raise ValueError('Invalid current approval state')
    for pin,spans in intervals.items():
        exposure=by_receipt[pin]
        channels[exposure['channel_id']]['current_approved_seconds']+=union_frames(spans)/exposure['rate']
    for row in channels.values():
        reviewed=row['approved']+row['rejected']
        row['recorded_review_acceptance']=row['approved']/reviewed if complete and reviewed else None
        row['approved_seconds_per_analysed_hour']=(3600*row['current_approved_seconds']/row['analysed_seconds']
            if complete and not row['unverified_approved'] and row['analysed_seconds'] else None)
    return dict(schema=SCHEMA,complete=complete,unmatched_clips=unmatched,
                unverified_approved_clips=unknown,channels=channels,training_authorized=False)
