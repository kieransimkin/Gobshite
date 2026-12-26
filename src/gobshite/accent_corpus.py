"""Local metadata inventory only: self-report is not an acoustic training label."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

from .dataset import write_jsonl
from .geezer_media import file_hash

SOURCE='https://mozilladatacollective.com/datasets/cmrt6zrob000zmm07yqwjlpwi'
RELEASE='cv-corpus-26.0-2026-06-12-british-english'
SCHEMA='gobshite.accent-corpus-lead.v1'
MAX_ROWS=350000
MAX_TSV=256*1024*1024
REQUIRED={'client_id','path','accents'}
# Exact observed lexical tags, never substrings of free-form demographics.
TAGS={'liverpool english':'scouse','scouse':'scouse','mild scouse':'scouse',
      'geordie':'geordie','glaswegian':'glaswegian','mancunian':'mancunian',
      'manchester':'mancunian','yorkshire':'yorkshire','yorkshire english':'yorkshire',
      'west yorkshire':'west-yorkshire','north yorkshire':'north-yorkshire',
      'south london':'south-london','belfast':'belfast','black country':'black-country',
      'cambridge english':'cambridgeshire','received pronunciation':'rp',
      'english rp':'rp','lancashire english':'lancashire','lancashire':'lancashire',
      'east midlands english':'east-midlands','essex':'essex','kent':'kentish'}
BROAD={'england english','scottish english','welsh english','northern irish',
       'irish english','england','british english','british','scottish'}


def scan(root,output,*,per_speaker=8,acknowledge_terms=False):
    if not acknowledge_terms:
        raise PermissionError('Review publisher terms; acknowledge private metadata research only')
    if type(per_speaker) is not int or not 1<=per_speaker<=50:
        raise ValueError('Choose 1–50 review leads per speaker and split')
    root=Path(root).resolve(strict=True)
    output=Path(output).resolve()
    if output.exists() or root.is_relative_to(output):
        raise FileExistsError('Choose a new output directory outside source root')
    speakers,paths={},set()
    counts=Counter()
    groups=defaultdict(set)
    leads=defaultdict(list)
    ambiguous=Counter()
    ambiguous_by_target=Counter()
    totals=Counter()
    hashes={}
    for split in ('train','dev','test'):
        index=root/(split+'.tsv')
        if index.stat().st_size>MAX_TSV:
            raise ValueError('Metadata file exceeds bounded size')
        before=file_hash(index)
        with index.open(encoding='utf-8-sig',newline='') as stream:
            reader=csv.DictReader(stream,delimiter='\t',strict=True)
            if (not reader.fieldnames or len(reader.fieldnames)!=len(set(reader.fieldnames))
                    or not REQUIRED<=set(reader.fieldnames)):
                raise ValueError('Expected Common Voice train/dev/test metadata TSV')
            for row in reader:
                totals[split]+=1
                if sum(totals.values())>MAX_ROWS:
                    raise ValueError('Corpus metadata exceeds bounded row count')
                if None in row or any(v is None for v in row.values()):
                    raise ValueError('Malformed Common Voice metadata row')
                client=row['client_id'].strip()
                clip=row['path']
                if not client or len(client)>512 or not re.fullmatch(r'[A-Za-z0-9_.-]{1,240}\.mp3',clip,re.I):
                    raise ValueError('Invalid corpus speaker grouping or clip filename')
                if clip in paths:
                    raise ValueError('Repeated audio path across official metadata')
                paths.add(clip)
                speaker=hashlib.sha256((RELEASE+':'+client).encode()).hexdigest()
                if speakers.setdefault(speaker,split)!=split:
                    raise ValueError('Publisher speaker group crosses official splits')
                # No holdout text, paths or tags are exported. Only aggregate
                # counts are recorded for the official test split.
                if split=='test':
                    continue
                tags={t.strip().casefold() for t in row['accents'].split('|') if t.strip()}
                targets={TAGS[t] for t in tags if t in TAGS}
                if len(targets)!=1 or tags-set(TAGS)-BROAD:
                    if targets:
                        ambiguous[split]+=1
                        for target in targets:
                            ambiguous_by_target[split,target]+=1
                    continue
                target=next(iter(targets))
                counts[(split,target)]+=1
                groups[(split,target)].add(speaker)
                key=(split,target,speaker)
                # Deterministic bounded selection independent of row order.
                priority=hashlib.sha256((RELEASE+':'+clip).encode()).hexdigest()
                entry=(priority,clip)
                pool=leads[key]
                pool.append(entry)
                pool.sort()
                if len(pool)>per_speaker:
                    pool.pop()
        if file_hash(index)!=before:
            raise ValueError('Corpus metadata changed during scan')
        hashes[split]=before
    rows=[]
    for (split,target,speaker),pool in sorted(leads.items()):
        for _,clip in pool:
            rows.append({'schema':SCHEMA,'source_url':SOURCE,'release':RELEASE,
                         'official_split':split,'candidate_dialect':target,
                         'speaker_group':'cv26-'+speaker,'audio':'clips/'+clip,
                         'label_basis':'exact self-reported accent tag; human review required',
                         'review':'pending','allow_training':False,'training_eligible':False})
    coverage={}
    for label in sorted(set(TAGS.values())):
        coverage[label]={s:{'clips':counts[s,label],'speaker_groups':len(groups[s,label]),
                             'ambiguous_tag_clips':ambiguous_by_target[s,label],
                             'review_leads':sum(len(pool) for (sp,t,_),pool in leads.items() if sp==s and t==label)}
                         for s in ('train','dev')}
    report={'schema':'gobshite.accent-corpus-audit.v1','source_url':SOURCE,'release':RELEASE,
            'official_rows':dict(totals),'official_speaker_groups':dict(Counter(speakers.values())),
            'metadata_sha256':hashes,'coverage':coverage,'ambiguous_tag_rows':dict(ambiguous),
            'review_leads':len(rows),'holdout_leads_exported':0,'training_cases_created':0,
            'output':str(output),'limitations':'Self-reported labels, no acoustic or file validation; only exact unambiguous recognised tags. No identity determination, redistribution or automatic training permission.'}
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    write_jsonl(output/'review-leads.jsonl',rows)
    write_jsonl(output/'summary.jsonl',[report])
    return report
