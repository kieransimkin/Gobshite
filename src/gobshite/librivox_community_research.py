"""Frozen community-attributed research leads, not acquisition eligibility.

Match exact catalogue identities and, where applicable, the exact work.
Never infer a narrator-wide accent from a performed character.
"""
from collections import Counter
import json

from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
from . import licensed_speech_priority as coverage
from . import licensed_speech_pending as cv

SCHEMA='gobshite.librivox-community-narrator-research.v1'
REGISTRY='community-regional-research-v1'
DIRECTORY='https://golding.wordpress.com/home/other-british-readers-on-librivox/'
BINDLE='https://librivox.org/adventures-of-bindle-by-herbert-jenkins/'
REVIEW='https://www.audiobooktreasury.com/adventures-of-bindle-by-herbert-jenkins-free-audio-book/'
# Reader, research region, evidence URL, optional exact publisher work,
# and evidence scope. These are third-party leads, never confirmed accents.
ROWS=(
    ('8978','scotland',DIRECTORY,None,'community-regional-list'),
    ('9331','scotland',DIRECTORY,None,'community-regional-list'),
    ('3577','scotland',DIRECTORY,None,'community-regional-list'),
    ('8171','scotland',DIRECTORY,None,'community-regional-list'),
    ('1230','scotland',DIRECTORY,None,'community-regional-list'),
    ('6094','wales',DIRECTORY,None,'community-regional-list'),
    ('5304','london',REVIEW,BINDLE,'work-specific-performance-review'),
)
MAX_EXAMPLES=3
require=discovery.require


def report(root,*,scan_sha256,gaps=None):
    root=cv.canonical_dir(root)
    priority.replay(root,scan_sha256=scan_sha256,count=1)
    registry={row[0]:row[1:] for row in ROWS}
    require(len(registry)==len(ROWS),'Duplicate community research identity')
    regions={row[1] for row in ROWS}
    scoped={region:(gaps or {}).get(region,0) for region in sorted(regions)}
    weights=coverage.weights(regions,scoped)
    raw=priority.bounded_bytes(root,'scan.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==scan_sha256,'Community research scan digest differs')
    manifest=json.loads(raw,object_pairs_hook=discovery.unique)
    counts=Counter()
    projects={ident:set() for ident in registry}
    examples={ident:[] for ident in registry}
    for page in manifest['pages']:
        raw=priority.bounded_bytes(root,page['snapshot'],discovery.MAX_BYTES)
        require(cv.sha(raw)==page['response_sha256'],'Community research page digest differs')
        for book in json.loads(raw,object_pairs_hook=discovery.unique)['books']:
            pub=discovery.publisher_url(book.get('url_librivox'))
            item=discovery.archive_item(book.get('url_iarchive'))
            if not pub or not item or book.get('language')!='English':
                continue
            project=discovery.numeric(book['id'])
            for track in book.get('sections',[]):
                readers=track.get('readers')
                name=track.get('file_name')
                if (track.get('language')!='English' or not isinstance(readers,list)
                        or len(readers)!=1 or not isinstance(readers[0],dict)
                        or not isinstance(name,str) or not discovery.FILENAME.fullmatch(name)):
                    continue
                ident=discovery.numeric(readers[0].get('reader_id'))
                lead=registry.get(ident)
                if lead is None or (lead[2] is not None and lead[2]!=pub):
                    continue
                counts[ident]+=1
                if project not in projects[ident] and len(examples[ident])<MAX_EXAMPLES:
                    examples[ident].append({'project_id':project,'section_id':discovery.numeric(track['id']),
                        'publisher_source':pub,'archive_item':item,'catalogue_filename':name,
                        'page_sha256':page['response_sha256']})
                projects[ident].add(project)
    leads=[]
    for ident,(region,source,work,scope) in registry.items():
        leads.append({'reader_id':ident,'reader_catalogue':discovery.reader_url(ident),
            'research_region':region,'regional_weight':weights[region],
            'evidence_url':source,'work_scope':work,'evidence_scope':scope,
            'projects_observed':len(projects[ident]),'sections_observed':counts[ident],
            'examples':examples[ident],'accent_confirmed':False,'acquisition_eligible':False,
            'training_eligible':False})
    leads.sort(key=lambda row:(-row['regional_weight'],not row['projects_observed'],
                              -row['projects_observed'],int(row['reader_id'])))
    require(cv.file_sha(root/'scan.json')==scan_sha256,'Community research scan changed')
    return {'schema':SCHEMA,'registry':REGISTRY,'registry_sha256':cv.row_hash(ROWS),
            'scan_sha256':scan_sha256,'regional_gaps':scoped,'leads':leads,
            'matched_readers':sum(bool(row['sections_observed']) for row in leads),
            'audio_downloaded':False,'training_authorized':False}
