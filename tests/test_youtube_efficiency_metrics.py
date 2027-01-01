"""Synthetic cohort tests: no live media or participant records."""
from gobshite.youtube_efficiency_metrics import summarize, union_frames


def exposure(pin='a',video='v',channel='c',frames=480000):
    return dict(receipt_sha256=pin,video_id=video,channel_id=channel,rate=48000,analysed_frames=frames)


def clip(start=0,end=48000,decision='approved',state='current',**changes):
    return dict(receipt_sha256='a',video_id='v',channel_id='c',rate=48000,
                start=start,end=end,decision=decision,approval_state=state)|changes


def test_union_excludes_overlap():
    assert union_frames([(0,10),(2,5),(8,20),(25,30)])==25
    report=summarize([exposure()],[clip(0,96000),clip(48000,144000)])
    row=report['channels']['c']
    assert row['approved']==2 and row['current_approved_seconds']==3
    assert row['approved_seconds_per_analysed_hour']==1080


def test_pending_is_not_rejected_and_inactive_not_current():
    row=summarize([exposure()],[clip(),clip(decision='pending'),clip(decision='rejected'),
                              clip(state='inactive')])['channels']['c']
    assert row['pending']==1 and row['rejected']==1 and row['approved']==2
    assert row['recorded_review_acceptance']==2/3
    assert row['inactive_approved']==1 and row['current_approved_seconds']==1


def test_unverified_current_approval_suppresses_duration_ratio_only():
    row=summarize([exposure()],[clip(state='unverified')])['channels']['c']
    assert row['recorded_review_acceptance']==1
    assert row['approved_seconds_per_analysed_hour'] is None


def test_exact_binding_mismatch_and_partial_census_suppress_ratios():
    report=summarize([exposure()],[clip(channel_id='other'),clip(end=480001),clip(receipt_sha256='other')])
    assert not report['complete'] and report['unmatched_clips']==3
    assert report['channels']['c']['approved_seconds_per_analysed_hour'] is None
    assert summarize([exposure()],[clip()],complete=False)['channels']['c']['recorded_review_acceptance'] is None


def test_unrelated_receipt_is_not_in_cohort():
    row=summarize([exposure()],[clip(),clip(receipt_sha256='other')])['channels']['c']
    assert row['approved']==1 and row['recorded_review_acceptance']==1


def test_zero_denominators_and_duplicate_exposure():
    import pytest
    row=summarize([exposure(frames=0)],[])['channels']['c']
    assert row['recorded_review_acceptance'] is None and row['approved_seconds_per_analysed_hour'] is None
    with pytest.raises(ValueError,match='Duplicate'):
        summarize([exposure(),exposure()],[])


def test_reviewed_videos_count_receipts_once_and_exclude_pending_only():
    exposures=[exposure(),exposure('b','w'),exposure('c','x')]
    clips=[clip(),clip(decision='rejected'),clip(decision='pending',receipt_sha256='b',video_id='w'),
           clip(decision='rejected',receipt_sha256='c',video_id='x')]
    row=summarize(exposures,clips)['channels']['c']
    assert row['videos']==3 and row['reviewed_videos']==2
