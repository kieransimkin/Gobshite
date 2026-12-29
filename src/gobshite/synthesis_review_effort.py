"""Bounded active final-review effort; missing input is unknown, never zero."""
import math

MAX_SECONDS=86400
BASIS='reviewer-reported-active-seconds'


def effort(seconds):
    if seconds is None:
        return None
    if (type(seconds) not in (int,float) or not math.isfinite(seconds)
            or not 0<seconds<=MAX_SECONDS):
        raise ValueError('Require positive bounded active review seconds or unknown')
    return {'basis':BASIS,'seconds':seconds}


def read(review):
    value=review.get('review_effort')
    if value is None:
        return None
    if (not isinstance(value,dict) or set(value)!={'basis','seconds'}
            or value['basis']!=BASIS or value['seconds'] is None):
        raise ValueError('Invalid final review effort record')
    return effort(value['seconds'])['seconds']
