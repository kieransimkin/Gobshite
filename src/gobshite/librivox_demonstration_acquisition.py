"""Recording-specific v4 reader-plan candidate policy.

Exact project, archive object, filename and sole reader must match the
publisher-linked evidence. No narrator-wide accent inference is made.
"""
import json
from . import librivox_reader_discovery as discovery
from . import librivox_narrator_attribution as attribution
from . import librivox_acquisition as lv
from . import licensed_speech_pending as cv

REGISTRY='accent-demonstration-recordings-v1'
# Frozen file bindings, independent of future registry changes.
FILES=(
    ('4218','dialect_accent_0909_librivox','dialectaccent_vol_01_11djc1.mp3'),
    ('1790','dialect_accent_0909_librivox','dialectaccent_vol_01_31db.mp3'),
    ('2588','dialect_accent_0909_librivox','dialectaccent_vol_01_02poh.mp3'),
    ('3470','celebration_dialects_accents_vol2_1312_librivox','dialectaccent_vol02_jcm_128kb.mp3'),
    ('8691','celebration_dialects_accents_vol2_1312_librivox','dialectaccent_vol02_sl_128kb.mp3'),
)
require=lv.require


def evidence():
    labels={r[0]:r[1:] for r in attribution.EVIDENCE}
    result={}
    for reader,item,name in FILES:
        url,ordinal,label,region=labels[reader]
        require(lv.WORKS[item][0]==url and lv.WORKS[item][1][name][0]==ordinal,
                'Demonstration registry differs from publisher file binding')
        result[(reader,item,name)]={'publisher_source':url,'section_ordinal':ordinal,
                                    'accent_lead':label,'regional_lead':region}
    return result


def valid_source(row):
    if row.get('reader_id') in discovery.READERS:
        return True
    from . import librivox_expanded_readers as extra
    if row.get('reader_id') in extra.READERS:
        return extra.valid_source(row)
    key=(row.get('reader_id'),row.get('archive_item'),row.get('catalogue_filename'))
    record=evidence().get(key)
    return (record is not None and row.get('publisher_source')==record['publisher_source']
            and row.get('accent_lead')==record['accent_lead']
            and row.get('accent_evidence')==record['publisher_source'])


def known_reader(reader):
    from . import librivox_expanded_readers as extra
    return reader in discovery.READERS or reader in extra.READERS or any(reader==r[0] for r in FILES)


def candidates(raw,offset,limit,count):
    require(type(count) is int and 1<=count<=10,'Invalid demonstration candidate budget')
    report=discovery.inspect(raw,offset=offset,limit=limit)
    registry=evidence()
    rows=[]
    seen=set()
    for book in json.loads(raw,object_pairs_hook=discovery.unique)['books']:
        pub=discovery.publisher_url(book.get('url_librivox'))
        item=discovery.archive_item(book.get('url_iarchive'))
        if book.get('language')!='English' or not pub or not item:
            continue
        for track in book.get('sections',[]):
            readers=track.get('readers')
            if (not isinstance(readers,list) or len(readers)!=1
                    or not isinstance(readers[0],dict) or track.get('language')!='English'):
                continue
            reader=discovery.numeric(readers[0].get('reader_id'))
            name=track.get('file_name')
            if not isinstance(name,str):
                continue
            key=(reader,item,name)
            lead=registry.get(key)
            if lead is None or pub!=lead['publisher_source']:
                continue
            require(key not in seen,'Repeated demonstration recording')
            seen.add(key)
            rows.append({'project_id':discovery.numeric(book['id']),
                'section_id':discovery.numeric(track['id']),'reader_id':reader,
                'reader_catalogue':discovery.reader_url(reader),
                'accent_lead':lead['accent_lead'],'accent_evidence':pub,
                'publisher_source':pub,'archive_item':item,'catalogue_filename':name,
                'material_kind':'scripted-read-speech','license_reference':lv.LICENSE,
                'accent_confirmed':False,'original_verified':False,'training_eligible':False})
    rows.sort(key=lambda row:(int(row['project_id']),int(row['reader_id']),int(row['section_id'])))
    return {**report,'source_rows':rows},rows[:count]


def build(raw,snapshots,*,offset,limit,count):
    from . import librivox_reader_acquisition as acquisition
    report,chosen=candidates(raw,offset,limit,count)
    require(set(snapshots)==set(acquisition.scope(chosen)),'Demonstration archive scope differs')
    rows=[]
    omitted={}
    total=0
    used=set()
    for lead in chosen:
        row,reason=acquisition.original(lead,snapshots[lead['archive_item']])
        if row is not None:
            key=acquisition.original_key(row)
            if key in used:
                reason='duplicate-published-digests'
            elif total+row['size']>lv.MAX_TOTAL:
                reason='outside-total-budget'
            else:
                used.add(key)
                rows.append(row)
                total+=row['size']
        if reason:
            omitted[reason]=omitted.get(reason,0)+1
    return {'schema':acquisition.DEMONSTRATION_PLAN,'registry':REGISTRY,
            'registry_sha256':cv.row_hash([[list(k),v] for k,v in evidence().items()]),
            'offset':offset,'limit':limit,'count':count,
            'catalogue_sha256':report['response_sha256'],
            'archive_metadata_sha256':{item:cv.sha(data) for item,data in snapshots.items()},
            'catalogue_leads':len(report['source_rows']),'checked_leads':len(chosen),
            'omitted':omitted,'source_rows':rows,'original_bytes':total,
            'training_authorized':False,'audio_downloaded':False}
