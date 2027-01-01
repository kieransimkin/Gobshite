"""Common final human review record validation for host and panel."""
import math
from . import synthesis_qualification as q


def build(body, *, decision, speaker, dialect, transcript, context, checks, evidence,
          active_review_seconds=None):
    from . import synthesis_corpus as c
    if active_review_seconds is not None and (
            type(active_review_seconds) not in (int,float)
            or not math.isfinite(active_review_seconds)
            or not 0<active_review_seconds<=86400):
        raise ValueError('Require positive bounded operator-reported active review seconds')
    if decision not in ('approved','rejected'):
        raise ValueError('Explicit final human review decision required')
    c.ident(speaker); c.text(dialect,100)
    q.tokens(transcript)
    if not isinstance(checks,dict) or set(checks)!=set(c.CHECKS) or any(type(v) is not bool for v in checks.values()):
        raise ValueError('Complete explicit review checklist required')
    if decision=='approved' and not all(checks.values()):
        raise PermissionError('Approval requires all checks')
    candidate=body['candidate']
    data=dict(decision=decision,speaker=speaker,dialect=dialect,transcript=transcript,
              context=c.claims(context,candidate['start'],candidate['end']),checks=checks,
              evidence_sha256=c.sha_bytes(q.attested(evidence).encode()),
              corrected_text_has_verified_alignment=False)
    if active_review_seconds is not None:
        data['active_review_seconds']=active_review_seconds
    if len(c.encoded(data).encode())>c.MAX_CONTEXT-128:
        raise ValueError('Review record exceeds size limit')
    return data
