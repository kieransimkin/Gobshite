"""Offline annotation workbench for a frozen local reference inventory.

The generated page contains task metadata only. The browser reads a chosen
local WAV, checks its digest, and exports explicitly selected decisions.
Finalisation validates the decisions with the existing SAA contract and
binds each annotation hash to a reproducible decision record.
"""
from importlib.resources import files
import json
import os
from pathlib import Path

from . import synthesis_pronunciation_qualification as qual
from . import synthesis_qualification as q
from . import synthesis_saa_reference as saa

REVIEW='gobshite.saa-annotation-review.v1'
DECISION='gobshite.saa-annotation-decision.v1'
MAX_REVIEW_BYTES=1024**2
EVIDENCE_CLASSES=('synthetic','independently-annotated-reported')


def metadata(prepared,protocol_pin,evidence_class):
    """Minimise the data given to the browser; no transcripts or predictions."""
    q.sha(protocol_pin)
    if evidence_class not in EVIDENCE_CLASSES:
        raise ValueError('Explicit reference evidence class required')
    passage,indexed=saa.task_index(prepared)
    definitions=qual.PASSAGE_FAMILIES if passage else qual.families()
    tasks=[]
    for (ident,family),item in indexed.items():
        word,a,b=definitions[family]
        q.sha(item['wav_sha256'])
        tasks.append({'id':ident,'family':family,'word':word,
                      'a':list(a),'b':list(b),'wav_sha256':item['wav_sha256'],
                      'filename':Path(item['wav']).name,
                      **{k:item[k] for k in ('rate','channels','frames','status')}})
    return {'prepared_sha256':q.digest(prepared),
            'annotation_protocol_sha256':protocol_pin,'evidence_class':evidence_class,
            'tasks':tasks}


def page(prepared,protocol_pin,evidence_class,*,hints=None,measure_effort=False):
    data=metadata(prepared,protocol_pin,evidence_class)
    if type(measure_effort) is not bool:
        raise ValueError('Require explicit effort measurement option')
    if measure_effort:
        data['measure_effort']=True
    if hints is not None:
        from .synthesis_saa_navigation import validate
        index=validate(prepared,hints,protocol_pin,evidence_class)
        data['navigation_hints_sha256']=q.digest(hints)
        for task in data['tasks']:
            row=index[(task['id'],task['family'])]
            task['navigation']={'status':row['status'],'viewport':row['viewport']}
    template=files('gobshite.data').joinpath('saa_annotator.html').read_text(encoding='utf-8')
    if template.count('__INITIAL_JSON__')!=1:
        raise ValueError('Invalid annotation workbench resource')
    # The JSON script element is data, not code. Escape HTML delimiters
    # including literal closing script tags in local filenames.
    raw=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    raw=raw.replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e')
    return template.replace('__INITIAL_JSON__',raw)


def write_page(root,prepared,protocol_pin,evidence_class,destination,*,hints=None,measure_effort=False):
    root=saa.local(root,True)
    path=Path(destination)
    if (not path.is_absolute() or path.resolve()!=path or path.exists() or
            path.is_symlink() or not path.parent.is_dir() or path.is_relative_to(root)
            or path.suffix.lower()!='.html'):
        raise ValueError('Require new private HTML output outside archive inputs')
    saa.task_index(prepared)
    for item in prepared['items']:
        saa.recheck(root,item)
    content=page(prepared,protocol_pin,evidence_class,hints=hints,measure_effort=measure_effort).encode('utf-8')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(content)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def assistance(review):
    if 'navigation_hints_sha256' in review:
        return q.sha(review['navigation_hints_sha256'])
    return None


def review_fields(review):
    return {'schema','prepared_sha256','annotation_protocol_sha256','evidence_class','decisions'}|(
        {'navigation_hints_sha256'} if 'navigation_hints_sha256' in review else set())


def decision_digest(review,row):
    """Canonical private evidence record; recoverable from the review file."""
    return q.digest({'schema':DECISION,'prepared_sha256':review['prepared_sha256'],
                     'annotation_protocol_sha256':review['annotation_protocol_sha256'],
                     'evidence_class':review['evidence_class'],'decision':row,
                     **({'navigation_hints_sha256':assistance(review)} if assistance(review) else {})})


def finalise(prepared,review,protocol_pin,evidence_class):
    """Convert a complete review draft to the existing annotation manifest."""
    data=metadata(prepared,protocol_pin,evidence_class)
    if (not isinstance(review,dict) or set(review)!=review_fields(review)
            or review['schema']!=REVIEW
            or any(review[k]!=data[k] for k in ('prepared_sha256','annotation_protocol_sha256','evidence_class'))):
        raise ValueError('Review belongs to a different inventory, protocol or evidence class')
    assistance(review)
    passage,indexed=saa.task_index(prepared)
    rows=review['decisions']
    if not isinstance(rows,list) or len(rows)!=len(indexed):
        raise ValueError('Every task must have a saved decision before finalisation')
    seen={}
    base={'id','family','wav_sha256','status'}
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError('Invalid workbench decision')
        key=(row.get('id'),row.get('family'))
        if key not in indexed or key in seen:
            raise ValueError('Unknown or duplicate workbench task')
        item=indexed[key]
        if row.get('wav_sha256')!=item['wav_sha256']:
            raise ValueError('Decision belongs to a different decoded WAV')
        if row.get('status')=='annotated':
            if set(row)!=base|{'reference','start','end'}:
                raise ValueError('Invalid saved annotation fields')
        elif row.get('status')=='excluded':
            if set(row)!=base|{'reason'}:
                raise ValueError('Invalid saved exclusion fields')
            if row['reason']=='unsupported-native-rate' and item['status']!='unsupported-native-rate':
                raise ValueError('Supported recording cannot be excluded for native rate')
        else:
            raise ValueError('Unknown saved decision')
        annotation={**row,'annotation_sha256':decision_digest(review,row)}
        if not passage:
            annotation.pop('family')
        seen[key]=annotation
    result=saa.template(prepared,protocol_pin,evidence_class=evidence_class)
    result['items']=[seen[key] for key in indexed]
    # Reuse the authoritative validator for reference classes, reasons,
    # native interval limits, completeness and overlaps.
    saa.annotations(prepared,result)
    return result


def read_review(path):
    path=saa.local(path)
    raw=saa.read(path,MAX_REVIEW_BYTES)
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:
                raise ValueError('Duplicate review JSON key')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique)


def write_annotations(root,prepared,review,protocol_pin,evidence_class,destination):
    root=saa.local(root,True)
    if Path(destination).resolve().is_relative_to(root):
        raise ValueError('Keep annotations outside archive inputs')
    result=finalise(prepared,review,protocol_pin,evidence_class)
    for item in prepared['items']:
        saa.recheck(root,item)
    saa.write_new(destination,result)
    return result
