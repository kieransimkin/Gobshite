"""Host-provisioned panel staging decisions. Browser requests carry digests only."""
from contextlib import closing
from pathlib import Path
import sqlite3

from . import youtube_audio as audio
from . import youtube_review_disposition as disposition
from . import youtube_review_draft as drafts
from . import youtube_review_bundle as bundles

SCHEMA = 'gobshite.youtube-panel-stage-manifest.v1'
MAX_ENTRIES = 100
STAGE_KEYS = {'corpus','review','review_sha256','pipeline_sha256','qualification',
              'qualification_sha256','group_sha256','grant_id'}


def validate_manifest(doc):
    if (not isinstance(doc,dict) or set(doc)!={'schema','decisions'}
            or doc['schema']!=SCHEMA or not isinstance(doc['decisions'],list)
            or len(doc['decisions'])>MAX_ENTRIES):
        raise ValueError('Invalid host stage manifest')
    seen=set()
    for decision in doc['decisions']:
        if (not isinstance(decision,dict) or set(decision)!={
                'item','prepared_pin','action','evidence_pin','stage_inputs','review_bundle_sha256'}
                or decision['action']!='stage'):
            raise ValueError('Require explicit bundle-bound host stage decision')
        for k in ('item','prepared_pin','evidence_pin','review_bundle_sha256'):
            disposition.pin(decision[k])
        if decision['item'] in seen:
            raise ValueError('Duplicate stage decision')
        seen.add(decision['item'])
        inputs=decision['stage_inputs']
        if not isinstance(inputs,dict) or set(inputs)!=STAGE_KEYS:
            raise ValueError('Invalid private stage inputs')
        for k in ('review_sha256','pipeline_sha256','qualification_sha256','group_sha256','grant_id'):
            disposition.pin(inputs[k])
        for k in ('corpus','review','qualification'):
            if not isinstance(inputs[k],str) or not Path(inputs[k]).is_absolute() or len(inputs[k])>4096:
                raise ValueError('Require absolute private input paths')
    return doc


def load_manifest(path, pin, state):
    from . import youtube_collection as collection
    path=collection.canonical(path)
    if collection.overlap(path,state.parent):
        raise ValueError('Keep stage manifest outside daemon workspace')
    doc=audio.load_json(path,256*1024)
    if audio.digest(doc)!=disposition.pin(pin):
        raise ValueError('Host stage manifest changed')
    return validate_manifest(doc)


def select(doc,item,prepared,observation):
    for value in (item,prepared,observation):
        disposition.pin(value)
    if doc is None:
        return None
    for d in doc['decisions']:
        if d['item']==item and d['prepared_pin']==prepared and d['evidence_pin']==observation:
            return d
    return None


def request_for(decision):
    return disposition.request('stage',decision['evidence_pin'],
        inputs_sha256=audio.digest({'stage_inputs':decision['stage_inputs'],
                                   'review_bundle_sha256':decision['review_bundle_sha256']}))


def status(root,decision,bound,guard,read_review):
    """Inspect a single provisioned decision. No staging or rights inference."""
    result=dict(state='not-provisioned',decision_sha256=None,receipt=None,
                training_authorized=False)
    if decision is None:
        return result
    result['decision_sha256']=audio.digest(decision)
    req=request_for(decision)
    key,prepared=bound['item_id'],bound['prepared_sha256']
    path=disposition.database(root)
    if not path.exists():
        result['state']='drafts-changed'
        return result
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('BEGIN')
        old=disposition.read(db,key,prepared) if drafts._table(db,'dispositions') else None
        if old is not None:
            if old['request']!=req:
                result['state']='disposed-other'
            else:
                result.update(state='staged',receipt=old)
            return result
        reserved=db.execute('SELECT sha256 FROM intents WHERE item_id=?',(key,)).fetchone() if drafts._table(db,'intents') else None
        intent=audio.digest({'prepared_sha256':prepared,'request':req})
        if reserved is not None and reserved!=(intent,):
            result['state']='reserved-other'
            return result
        try:
            bundle=bundles.locked_bundle(db,bound)
            if audio.digest(bundle)!=decision['review_bundle_sha256']:
                raise ValueError('Saved review bundle changed')
            review=read_review(decision['stage_inputs'])
            if audio.digest(review)!=decision['stage_inputs']['review_sha256']:
                raise ValueError('Independent review changed')
            bundles.match_review(bundle,review)
            guard()
        except (ValueError,PermissionError,OSError):
            result['state']='reserved-unavailable' if reserved else 'drafts-changed'
            return result
        result['state']='retry' if reserved else 'provisioned'
        return result


def submit(doc,item,prepared,observation,decision_pin,decide):
    decision=select(doc,item,prepared,observation)
    if decision is None or audio.digest(decision)!=disposition.pin(decision_pin):
        raise PermissionError('No matching pinned host stage decision')
    receipt=decide(**decision)
    disposition.validate(receipt,item,prepared)
    if receipt['request']!=request_for(decision):
        raise ValueError('Stage receipt differs from requested decision')
    return {'decision_sha256':decision_pin,'receipt':receipt,'training_authorized':False}
