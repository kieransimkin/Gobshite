"""Explore novel catalogue readers without modifying legacy acquisition replay.

Only retained English single-reader catalogue metadata is inspected. This is
a queue for attribution research, not evidence of a regional accent, original
file eligibility, speaker identity, or permission to acquire recordings.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from . import librivox_reader_discovery as discovery
from . import librivox_reader_priority as priority
from . import licensed_speech_pending as cv
from .dataset import write_jsonl

SCHEMA='gobshite.librivox-novel-narrators.v1'
MAX_CANDIDATES=64
require=discovery.require


def explore(root,*,scan_sha256,limit=MAX_CANDIDATES):
    root=cv.canonical_dir(root)
    require(type(limit) is int and 1<=limit<=MAX_CANDIDATES,
            'Invalid narrator exploration limit')
    # Preserve and replay the historical eight-reader scan contract unchanged.
    priority.replay(root,scan_sha256=scan_sha256,count=1)
    raw=priority.bounded_bytes(root,'scan.json',priority.MAX_MANIFEST)
    require(cv.sha(raw)==scan_sha256,'Exploration scan digest differs')
    manifest=json.loads(raw,object_pairs_hook=discovery.unique)
    counts=Counter()
    examples={}
    known=set()
    seen_sections=set()
    checked=0
    for page in manifest['pages']:
        raw=priority.bounded_bytes(root,page['snapshot'],discovery.MAX_BYTES)
        require(cv.sha(raw)==page['response_sha256'],'Exploration page digest differs')
        books=json.loads(raw,object_pairs_hook=discovery.unique)['books']
        for book in books:
            publisher=discovery.publisher_url(book.get('url_librivox'))
            archive=discovery.archive_item(book.get('url_iarchive'))
            if not publisher or not archive or book.get('language')!='English':
                continue
            project=discovery.numeric(book['id'])
            per_reader={}
            for track in book.get('sections',[]):
                section=discovery.numeric(track['id'])
                require(section not in seen_sections,'Repeated exploration section')
                seen_sections.add(section)
                readers=track.get('readers')
                filename=track.get('file_name')
                if (not isinstance(readers,list) or len(readers)!=1
                        or not isinstance(readers[0],dict)
                        or track.get('language')!='English'
                        or not isinstance(filename,str) or not discovery.FILENAME.fullmatch(filename)):
                    continue
                reader=discovery.numeric(readers[0].get('reader_id'))
                checked+=1
                if reader in discovery.READERS:
                    known.add(reader)
                    continue
                old=per_reader.get(reader)
                if old is None or int(section)<int(old['section_id']):
                    per_reader[reader]={'project_id':project,'section_id':section,
                        'catalogue_filename':filename,'publisher_source':publisher,
                        'archive_item':archive,'page_sha256':page['response_sha256']}
            for reader,example in per_reader.items():
                counts[reader]+=1
                # Stable earliest project/section evidence, not arbitrary track order.
                old=examples.get(reader)
                if old is None or (int(example['project_id']),int(example['section_id'])) < (
                        int(old['project_id']),int(old['section_id'])):
                    examples[reader]=example
    # More distinct projects offer more potential source material, but do not
    # establish its dialect. Limit to one research task per narrator ID.
    ordered=sorted(counts,key=lambda reader:(-counts[reader],int(reader)))
    candidates=[{'reader_id':reader,'reader_catalogue':discovery.reader_url(reader),
                 'projects_observed':counts[reader],'example':examples[reader],
                 'attribution_status':'unresearched','regional_lead':None,
                 'accent_confirmed':False,'original_verified':False,
                 'training_eligible':False} for reader in ordered[:limit]]
    require(cv.file_sha(root/'scan.json')==scan_sha256,'Exploration scan changed')
    return {'schema':SCHEMA,'scan_sha256':scan_sha256,'candidate_limit':limit,
            'eligible_sections_examined':checked,'known_reader_ids_observed':len(known),
            'novel_reader_ids_observed':len(counts),'omitted_novel_reader_ids':max(0,len(counts)-limit),
            'candidates':candidates,'audio_downloaded':False,'training_authorized':False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scan_directory',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--scan-sha256',required=True)
    parser.add_argument('--limit',type=int,default=MAX_CANDIDATES)
    args=parser.parse_args(argv)
    output=args.output
    require(output.is_absolute() and output.resolve()==output and output.parent.is_dir()
            and not output.exists() and not output.is_symlink() and not output.is_junction(),
            'Choose a fresh private exploration output')
    require(not output.is_relative_to(cv.canonical_dir(args.scan_directory)),
            'Separate exploration output from retained scan')
    report=explore(args.scan_directory,scan_sha256=args.scan_sha256,limit=args.limit)
    write_jsonl(output,[report])
    print(json.dumps({k:report[k] for k in ('novel_reader_ids_observed',
        'omitted_novel_reader_ids','known_reader_ids_observed','training_authorized')},sort_keys=True))


if __name__=='__main__':
    main()
