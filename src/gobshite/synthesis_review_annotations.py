"""Preserve saved human annotation timing, without extending its authority."""
from . import youtube_review_bundle as bundles
from . import youtube_review_draft as drafts
from . import youtube_phonetic_draft as phonetic
from . import youtube_acoustic_draft as acoustic
from . import youtube_review_readiness as readiness
from . import synthesis_qualification as q

SCHEMA='gobshite.scoped-review-annotations.v1'


def validate_bundle(bundle, pin, source, observation_sha256, review):
    """Recheck the exact confirmed bundle and its prepared-source clock."""
    q.sha(pin)
    if (not isinstance(bundle,dict) or set(bundle)!={'schema','binding','transcript','acoustic','phonetic',
            'training_authorized','submission_authorized'} or bundle['schema']!=bundles.SCHEMA
            or bundle['training_authorized'] is not False or bundle['submission_authorized'] is not False
            or q.digest(bundle)!=pin):
        raise ValueError('Saved review bundle changed')
    b=bundle['binding']
    if (not isinstance(b,dict) or set(b)!={'item_id','prepared_sha256','observation_sha256','frames','source_start'}
            or b!=drafts.binding(b['item_id'],b['prepared_sha256'],b['observation_sha256'],b['frames'],b['source_start'])
            or b['source_start']!=source['start'] or b['frames']!=source['end']-source['start']
            or b['observation_sha256']!=q.sha(observation_sha256)):
        raise ValueError('Saved bundle source clock differs')
    for name,schema,field in (('transcript',drafts.SCHEMA,'rows'),('acoustic',acoustic.SCHEMA,'intervals'),
                              ('phonetic',phonetic.SCHEMA,'rows')):
        receipt=bundle[name]
        keys={'schema','binding','revision',field,'human_confirmation_declared','training_authorized'}
        if name=='phonetic':
            keys.add('transcript_sha256')
        if not isinstance(receipt,dict) or set(receipt)!={'record','draft_sha256'}:
            raise ValueError('Invalid saved annotation receipt')
        r=receipt['record']
        if (not isinstance(r,dict) or set(r)!=keys or r['schema']!=schema or r['binding']!=b
                or type(r['revision']) is not int or r['revision']<1
                or r['human_confirmation_declared'] is not True or r['training_authorized'] is not False
                or q.digest(r)!=q.sha(receipt['draft_sha256'])):
            raise ValueError('Saved annotation receipt changed')
    t,a,p=(bundle[k]['record'] for k in ('transcript','acoustic','phonetic'))
    if p['transcript_sha256']!=bundle['transcript']['draft_sha256']:
        raise ValueError('Phonetic transcript revision differs')
    drafts.validate_rows(t['rows'],True,b['frames'])
    acoustic.validate_intervals(a['intervals'],True,b['frames'])
    phonetic.validate_rows(p['rows'],True,t['rows'])
    if not readiness.report(b,bundle['transcript'],bundle['acoustic'],bundle['phonetic'])['draft_checks_clear']:
        raise ValueError('Outstanding saved review draft checks')
    bundles.match_review(bundle,review)


def project(bundle,pin,source,candidate,evidence):
    """Project a previously validated bundle onto an exact qualified clip.

    Frames remain absolute on the decoded native source timeline.
    The original revision digests identify the private full records;
    they are not hashes of the scoped rows.
    """
    b=bundle['binding']
    offset=b['source_start']
    start,end=candidate['start'],candidate['end']
    if not source['start']<=start<end<=source['end']:
        raise ValueError('Annotation scope outside source')
    words=[]
    for i,w in enumerate(bundle['transcript']['record']['rows']):
        lo,hi=offset+int(w['start']),offset+int(w['end'])
        if hi<=start or end<=lo:
            continue
        if not start<=lo<hi<=end:
            raise ValueError('Qualified clip cuts a reviewed word')
        phones=bundle['phonetic']['record']['rows'][i]['phones']
        words.append(dict(bundle_word_index=i,text=w['text'].strip(),start=lo,end=hi,
            phones=[dict(phone=p['phone'],start=offset+p['start'],end=offset+p['end']) for p in phones]))
    if not words or [(w['text'],w['start'],w['end'],[p['phone'] for p in w['phones']]) for w in words]!=[
            (w['text'],w['start'],w['end'],w['phones']) for w in sorted(evidence['words'],key=lambda w:w['start'])]:
        raise ValueError('Scoped annotations differ from independently reviewed words')
    if ' '.join(w['text'] for w in words)!=candidate['text']:
        raise ValueError('Scoped annotation transcript differs')
    intervals=[]
    for r in bundle['acoustic']['record']['intervals']:
        lo,hi=max(start,offset+r['start']),min(end,offset+r['end'])
        if lo<hi:
            intervals.append({**r,'start':lo,'end':hi})
    return dict(schema=SCHEMA,bundle_sha256=pin,binding=b,
        revisions={name:dict(sha256=bundle[name]['draft_sha256'],revision=bundle[name]['record']['revision'])
                   for name in ('transcript','acoustic','phonetic')},
        coordinate_system='absolute-native-source-frames',sample_rate=source['rate'],scope=[start,end],
        applies_to='staged-transcript',words=words,acoustic_intervals=intervals,
        phone_boundaries_independently_verified=False,acoustic_scores_calibrated=False,
        training_authorized=False)
