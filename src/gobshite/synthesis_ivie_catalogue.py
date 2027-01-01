"""Map a saved Oxford IViE catalogue to an already acquired local archive."""
import argparse
from collections import Counter, defaultdict
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re

from . import synthesis_ivie_import as ivie
from . import synthesis_ivie_preflight as pre
from . import synthesis_prominence_benchmark as bench

SCHEMA='gobshite.ivie-catalogue-mapping.v1'
MAX_HTML=16*1024**2
MAX_ENTRIES=100000
ID=re.compile(r'[a-z0-9][a-z0-9_-]{0,127}',re.I)
STYLES={s.replace('-',' '):s for s in ivie.STYLES}
# Explicit aliases; unknown publisher task names require review.
STYLES.update({'conversation':'free-conversation','maptask':'map-task',
               'free conv':'free-conversation','conv':'free-conversation'})


class Rows(HTMLParser):
    """Extract leaf table rows, including metadata rows without audio links."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.rows=[]
        self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag=='tr':
            if self.stack:
                self.stack[-1]['nested']=True
            self.stack.append({'cells':[],'cell':None,'nested':False})
        elif tag in ('td','th') and self.stack:
            self.stack[-1]['cell']=[]
    def handle_data(self,data):
        self.text.append(data)
        if self.stack and self.stack[-1]['cell'] is not None:
            self.stack[-1]['cell'].append(data)
    def handle_endtag(self,tag):
        if not self.stack:
            return
        row=self.stack[-1]
        if tag in ('td','th') and row['cell'] is not None:
            row['cells'].append(' '.join(''.join(row['cell']).split()))
            row['cell']=None
        elif tag=='tr':
            self.stack.pop()
            if not row['nested']:
                self.rows.append(row['cells'])


def group(kind,value):
    return bench.digest(['ivie-revised-catalogue-v1',kind,value.casefold()])


def catalogue(raw):
    if not isinstance(raw,bytes) or len(raw)>MAX_HTML:
        raise ValueError('Bound saved catalogue HTML')
    parser=Rows()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    match=re.search(r'Your search has returned\s+([0-9]+)\s+matches', ' '.join(parser.text),re.I)
    if not match or not 1<=int(match[1])<=10000:
        raise ValueError('Require publisher result count')
    rows=[]
    seen=set()
    for cells in parser.rows:
        cells=[c for c in cells if c]
        if len(cells)<7 or cells[1].casefold() not in ivie.REGIONS:
            continue
        ident,region,primary,secondary,_,style,_=cells[:7]
        region=region.casefold()
        style=STYLES.get(style.casefold())
        if not ID.fullmatch(ident) or ident.casefold() in seen or style is None:
            raise ValueError('Unexpected or duplicate catalogue recording metadata')
        def speaker(code):
            if not re.fullmatch(r'[A-Za-z]+:[fm]:[0-9]+',code,re.I):
                raise ValueError('Unsupported publisher participant code')
            if code.split(':')[0].casefold()!=region:
                raise ValueError('Participant region differs from catalogue variety')
            return group('speaker',code)
        primary_pin=speaker(primary)
        people={primary_pin}
        if secondary.casefold()!='n/a':
            people.add(speaker(secondary))
        if style in ('map-task','free-conversation') and len(people)<2:
            raise ValueError('Missing secondary participant in paired speech')
        seen.add(ident.casefold())
        rows.append(dict(recording_id=ident,region=region,style=style,
            source_group_sha256=group('recording',ident),
            speaker_group_sha256=primary_pin,participant_group_sha256s=sorted(people)))
    if len(rows)!=int(match[1]):
        raise ValueError('Parsed catalogue count differs from publisher count')
    return sorted(rows,key=lambda r:r['recording_id'].casefold())


def local_index(root,suffixes):
    if (not isinstance(suffixes,dict) or set(suffixes)!=set(pre.FIELDS)
            or len(set(suffixes.values()))!=3 or suffixes['wav'].casefold()!='.wav'
            or any(not isinstance(v,str) or not re.fullmatch(r'\.[a-z0-9._-]{1,32}',v,re.I)
                   for v in suffixes.values())):
        raise ValueError('Require explicit distinct local asset suffixes')
    index=defaultdict(list)
    entries=0
    def fail(error):
        raise error
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=fail):
        base=Path(directory)
        entries+=len(dirs)+len(files)
        if entries>MAX_ENTRIES:
            raise ValueError('Local archive entry limit exceeded')
        dirs[:]=sorted(d for d in dirs if not (base/d).is_symlink() and not (base/d).is_junction())
        for name in files:
            path=base/name
            if path.is_symlink() or path.is_junction() or not path.is_file():
                continue
            for field,suffix in suffixes.items():
                if name.casefold().endswith(suffix.casefold()):
                    stem=name[:-len(suffix)].casefold()
                    if ID.fullmatch(stem):
                        index[stem,field].append((path.relative_to(root).as_posix(),path.stat().st_size))
    return index


def map_local(root,raw,*,catalogue_sha256,suffixes,rights_evidence,terms_acknowledged):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
        raise ValueError('Require canonical private local corpus directory')
    if terms_acknowledged is not True or hashlib.sha256(raw).hexdigest()!=bench.pin(catalogue_sha256):
        raise ValueError('Catalogue pin or research terms differ')
    bench.attested(rights_evidence)
    rows=catalogue(raw)
    index=local_index(root,suffixes)
    diagnostics=[]
    batches=[]
    batch=[]
    size=0
    for row in rows:
        ident=row['recording_id']
        choices={k:index.get((ident.casefold(),k),[]) for k in pre.FIELDS}
        missing=[k for k,v in choices.items() if not v]
        ambiguous=[k for k,v in choices.items() if len(v)>1]
        if ambiguous or missing:
            status='ambiguous-assets' if ambiguous else 'missing-assets'
        elif any(v[0][1]>(ivie.MAX_ASSET if k=='wav' else 2*1024**2) for k,v in choices.items()):
            status='oversized-assets'
        else:
            status='mapped'
            n=sum(v[0][1] for v in choices.values())
            if n>ivie.MAX_TOTAL:
                raise ValueError('Recording exceeds preflight budget')
            if batch and (len(batch)>=pre.MAX_RECORDINGS or size+n>ivie.MAX_TOTAL):
                batches.append(batch)
                batch=[]
                size=0
            batch.append({**{k:v for k,v in row.items() if k!='recording_id'},
                          **{k:v[0][0] for k,v in choices.items()}})
            size+=n
        diagnostics.append(dict(recording_id=ident,region=row['region'],style=row['style'],
                                status=status,missing=missing,ambiguous=ambiguous))
    if batch:
        batches.append(batch)
    counts=Counter(d['status'] for d in diagnostics)
    strata=Counter((d['region'],d['style'],d['status']) for d in diagnostics)
    return dict(schema=SCHEMA,catalogue_sha256=catalogue_sha256,
        catalogue_recordings=len(rows),status_counts=dict(sorted(counts.items())),
        strata=[dict(region=r,style=s,status=t,recordings=n) for (r,s,t),n in sorted(strata.items())],
        diagnostics=diagnostics,inventory_batches=[
            dict(schema=pre.SCHEMA,rights_evidence=rights_evidence,terms_acknowledged=True,
                 training_authorized=False,recordings=b) for b in batches],
        training_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('catalogue_html')
    parser.add_argument('--catalogue-sha256',required=True)
    parser.add_argument('--orthographic-suffix',required=True)
    parser.add_argument('--prominence-suffix',required=True)
    parser.add_argument('--rights-evidence',required=True)
    parser.add_argument('--acknowledge-terms',action='store_true')
    args=parser.parse_args()
    path=Path(args.catalogue_html)
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Require regular local HTML snapshot')
    with path.open('rb') as stream:
        raw=stream.read(MAX_HTML+1)
    result=map_local(args.root,raw,catalogue_sha256=args.catalogue_sha256,
        suffixes=dict(wav='.wav',orthographic=args.orthographic_suffix,prominence=args.prominence_suffix),
        rights_evidence=args.rights_evidence,terms_acknowledged=args.acknowledge_terms)
    print(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False))


if __name__=='__main__':
    main()
