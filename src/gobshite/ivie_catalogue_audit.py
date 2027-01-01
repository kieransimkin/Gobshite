"""Offline counts-only importer for the original Oxford IViE search catalogue.

This corpus includes recordings made of adolescents. No file links, speaker
identifiers, initials, or audio are exported, and no acquisition is authorized.
"""
import argparse
from collections import Counter, defaultdict
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import licensed_speech_priority as priority
from .dataset import write_jsonl

SCHEMA='gobshite.ivie-catalogue-audit.v1'
SOURCE='https://www.phon.ox.ac.uk/files/apps/old_IViE/results.php'
MAX_BYTES=16*1024**2
MAX_ROWS=10000
HEADER=('Audio files','Variety','Style','File #','Speaker #','Initials','Gender')
REGIONS={'Liverpool':'north-west','Newcastle':'north-east','Belfast':'northern-ireland',
         'London':'london','Cardiff':'wales','Bradford':'yorkshire','Leeds':'yorkshire',
         'Cambridge':'east-of-england','Dublin':None}
require=manager.require


class Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.row=None
        self.cell=None
        self.active=False
        self.headers=0
        self.rows=[]
        self.declared=[]
        self.hidden=0
        self.text=[]

    def finish_cell(self):
        if self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell=None

    def finish_row(self):
        self.finish_cell()
        if self.row is not None:
            if tuple(self.row)==HEADER:
                require(self.headers==0,'Repeated IViE catalogue header')
                self.headers+=1
                self.active=True
            elif self.active and any(self.row):
                require(len(self.rows)<MAX_ROWS,'IViE record budget exceeded')
                self.rows.append(self.row)
        self.row=None

    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):
            self.hidden+=1
        if self.hidden:
            return
        if tag=='tr':
            self.finish_row()
            self.row=[]
        elif tag in ('td','th') and self.row is not None:
            self.finish_cell()
            self.cell=[]

    def handle_endtag(self,tag):
        if tag in ('script','style'):
            self.hidden=max(0,self.hidden-1)
            return
        if self.hidden:
            return
        if tag in ('td','th'):
            self.finish_cell()
        elif tag=='tr':
            self.finish_row()
        elif tag=='table':
            self.finish_row()
            self.active=False

    def handle_data(self,data):
        if not self.hidden:
            self.text.append(data)
            if self.cell is not None:
                self.cell.append(data)


def inspect(raw,*,snapshot_sha256,gaps=None):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,'Invalid bounded IViE snapshot')
    require(cv.sha(raw)==manager.pending.pin(snapshot_sha256),'IViE snapshot digest differs')
    parser=Table()
    # Original site predates UTF-8; its English field names are ASCII.
    parser.feed(raw.decode('latin-1'))
    parser.close()
    parser.finish_row()
    declared=re.findall(r'\b([0-9]{1,5})\s+records?\s+found\b',
                        ' '.join(parser.text),flags=re.I)
    require(parser.headers==1 and len(declared)==1
            and int(declared[0])==len(parser.rows)<=MAX_ROWS,
            'IViE catalogue count or header differs')
    by_city=defaultdict(Counter)
    speakers=defaultdict(set)
    seen={}
    speaker_city={}
    for row in parser.rows:
        require(len(row)==7,'Malformed IViE catalogue row')
        name,city,style,file_no,speaker,_,_=row
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.wav',name,re.I)
                and city in REGIONS and re.fullmatch(r'[A-Za-z][A-Za-z /-]{0,63}',style)
                and re.fullmatch(r'[0-9]{1,5}',file_no)
                and re.fullmatch(r'[0-9]{1,5}',speaker),'Invalid IViE catalogue field')
        key=name.casefold()
        require(key not in seen,'Duplicate IViE catalogue filename')
        seen[key]=(city,style)
        speaker=int(speaker)
        require(speaker not in speaker_city or speaker_city[speaker]==city,
                'Conflicting IViE speaker variety')
        speaker_city[speaker]=city
        speakers[city].add(speaker)
        by_city[city][style]+=1
    regions={r for r in REGIONS.values() if r}
    weights=priority.weights(regions,{} if gaps is None else gaps)
    cities=[{'variety':city,'regional_lead':region,'regional_weight':weights.get(region,1),
             'catalogue_records':sum(by_city[city].values()),'catalogue_speakers':len(speakers[city]),
             'style_counts':dict(sorted(by_city[city].items()))}
            for city,region in REGIONS.items()]
    cities.sort(key=lambda row:(-row['regional_weight'],-row['catalogue_records'],row['variety']))
    return {'schema':SCHEMA,'publisher_catalogue':SOURCE,'snapshot_sha256':snapshot_sha256,
            'catalogue_records':len(parser.rows),'varieties':cities,
            'participant_age_caution':'adolescents-at-recording',
            'access_basis':'academic-research-only; no commercial use',
            'acquisition_eligible':False,'audio_downloaded':False,'training_authorized':False}


def audit(snapshot,output,*,snapshot_sha256,workspace=None):
    path=manager.canonical(snapshot)
    target=manager.canonical(output,missing=True)
    require(not target.exists() and path!=target,'Choose fresh catalogue audit output')
    if workspace is not None:
        workspace=manager.canonical(workspace,directory=True)
        require(not manager.overlap(target,workspace),'Separate output from coverage workspace')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    gaps,coverage_pin,coverage_status=priority.coverage_feedback(workspace)
    report=inspect(raw,snapshot_sha256=snapshot_sha256,gaps=gaps)
    require(cv.file_sha(path)==snapshot_sha256,'IViE snapshot changed')
    report.update({'coverage_sha256':coverage_pin,'coverage_status':coverage_status})
    write_jsonl(target,[report])
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--snapshot-sha256',required=True)
    parser.add_argument('--workspace',type=Path)
    args=parser.parse_args(argv)
    report=audit(args.snapshot,args.output,snapshot_sha256=args.snapshot_sha256,workspace=args.workspace)
    print(json.dumps(report,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
