"""Private corpus feedback adapter: aggregate counts only, never permission."""
import json

from . import synthesis_qualification as q
from . import synthesis_schedule as schedule
from . import synthesis_coverage_index as index
from . import synthesis_research_coverage as coverage
from .synthesis_corpus import Corpus

MAX_QUALIFICATION = 8*1024**2


def current(binding, targets, *, sources=None, as_of=None):
    """Advance the existing default index, then return usable counts or None.

    Never create a missing corpus. Qualification and corpus paths are bound
    by the collection plan. The caller handles unavailable feedback without
    changing any source authorization.
    """
    registry = schedule.local(str(binding['registry']))
    report_path = schedule.local(str(binding['qualification']))
    pin = q.sha(binding['qualification_sha256'])
    with report_path.open('rb') as stream:
        raw = stream.read(MAX_QUALIFICATION+1)
    if len(raw)>MAX_QUALIFICATION:
        raise ValueError('Qualification exceeds collection feedback budget')
    qualification = json.loads(raw)
    if q.digest(qualification)!=pin:
        raise PermissionError('Collection feedback qualification changed')
    corpus = Corpus(registry,research_only=True)
    report = index.current(corpus,targets,qualification_report=qualification,
                           qualification_sha256=pin,sources=sources,as_of=as_of)
    # Do not steer from incomplete or mixed-qualification inventories.
    complete = not report['truncated'] and not report['excluded_other_qualification']
    counts = coverage.baseline(report,targets) if complete else None
    status = {'status':'ready' if complete else 'incomplete',
              'feedback_applied':complete, 'qualification_sha256':pin,
              'targets_sha256':report['targets_sha256'],
              'profiles_sha256':report['profiles_sha256'],
              'unindexed_approved_rows':report['unindexed_approved_rows'],
              'excluded_other_qualification':report['excluded_other_qualification'],
              'excluded_revoked_or_expired':report['excluded_revoked_or_expired'],
              'regions':report['regions'], 'diversity':report['diversity'], 'training_authorized':False}
    if complete and 'target_alias_coverage' in report:
        status['target_alias_coverage'] = report['target_alias_coverage']
    if 'word_timing_coverage' in report:
        status['word_timing_coverage'] = report['word_timing_coverage']
    if complete and 'youtube_publisher_outcomes' in report:
        status['youtube_publisher_outcomes'] = report['youtube_publisher_outcomes']
    if complete and sources is not None:
        status['source_outcomes'] = report['source_outcomes']
        status['source_shares'] = report['source_shares']
    return status,counts
