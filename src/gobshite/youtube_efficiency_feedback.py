"""Reuse existing idle-worker and collection coverage report for bounded local audits."""
import os
from pathlib import Path
import sys

from . import youtube_audio as audio
from . import youtube_efficiency_policy as policy


def inventory_binding(state):
    value=os.environ.get('GOBSHITE_YOUTUBE_COLLECTION')
    if not value:
        return None,None
    path=Path(value)
    if (not path.is_absolute() or path.resolve()!=path or path.is_relative_to(Path(state).parent)):
        raise ValueError('Require private YouTube inventory')
    doc=audio.load_json(path,256*1024)
    if not isinstance(doc,dict) or doc.get('schema')!='gobshite.youtube-collection.v1':
        raise ValueError('Invalid YouTube inventory')
    return path,audio.digest(doc)


def binding(state,plan_pin,qualification_pin):
    path,pin=inventory_binding(state)
    if path is None:
        return None,None
    return path,dict(plan_sha256=plan_pin,inventory_sha256=pin,
                     qualification_sha256=qualification_pin)


def refresh(state,plan_pin,research,previous,now,cancelled,*,outcomes=None,audit=None):
    """Only existing authorized inputs; retain original timestamp on cache reuse."""
    if research is None or cancelled():
        return None
    try:
        path,bound=binding(state,plan_pin,research['qualification_sha256'])
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return None
    if bound is None:
        return None
    if policy.fresh(previous,bound,now):
        return previous
    result=dict(schema=policy.SCHEMA,**bound,as_of_epoch=now,
                status='unavailable',training_authorized=False,
                publisher_outcomes_sha256=audio.digest(outcomes) if outcomes is not None else None)
    try:
        print('gobshite: auditing committed YouTube publisher efficiency',file=sys.stderr,flush=True)
        if audit is None:
            from .youtube_publisher_efficiency import report
            def audit(*args,**kwargs):
                return report(*args,**kwargs,incremental=True)
        measured=audit(state,path,research['registry'],research['qualification_sha256'],cancelled=cancelled)
        if cancelled() or binding(state,plan_pin,research['qualification_sha256'])!=(path,bound):
            return None
        if (not isinstance(measured,dict) or measured.get('schema')!=policy.AUDIT
                or measured.get('training_authorized') is not False):
            raise ValueError('Invalid efficiency audit')
        result.update(status='ready',audit=measured)
        # Reject malformed metrics before persisting them. Incomplete but
        # valid audits remain visible as diagnostics and produce no bonus.
        policy.bonuses(result,bound,now)
        print('gobshite: publisher efficiency audit complete',file=sys.stderr,flush=True)
    except Exception as exc:
        result.pop('audit',None)
        result['status']='unavailable'
        print(f'gobshite: publisher efficiency deferred ({type(exc).__name__})',file=sys.stderr,flush=True)
    return None if cancelled() else result
