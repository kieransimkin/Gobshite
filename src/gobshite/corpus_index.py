"""Offline speech corpus inventory; never treats read scripts as approved rewrite pairs."""
from __future__ import annotations

import csv
from collections import Counter
import hashlib
import io
from pathlib import Path
import re

from .dataset import write_jsonl

SLR83_URL = 'https://www.openslr.org/83/'
SLR83_LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'
ATTRIBUTION = 'Google, Inc. (2018–2019); Demirsahin, Kjartansson, Gutkin and Rivera (2020)'
REGIONS = {'ir':'Irish English','mi':'Midlands English','no':'Northern English',
           'sc':'Scottish English','so':'Southern English','we':'Welsh English'}
UTTERANCE = re.compile(r'(?P<region>ir|mi|no|sc|so|we)[fm]_(?P<speaker>[0-9]{5})_[0-9]{11}')
LINE = re.compile(r'[A-Za-z0-9_-]{1,80}')
MAX_INDEX = 8 * 1024 * 1024


def slr83_rows(data):
    """Parse documented script ID, utterance ID and transcript columns."""
    reader = csv.reader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
    seen = {}
    for row in reader:
        if not row or not any(x.strip() for x in row):
            continue
        if len(row) != 3:
            raise ValueError(f'Expected three CSV columns at line {reader.line_num}')
        line, utterance, transcript = row
        line, utterance = line.strip(), utterance.strip()
        if not seen and line.casefold().replace('_','') == 'lineid' and utterance.casefold().replace('_','') in ('fileid','utteranceid'):
            continue
        match = UTTERANCE.fullmatch(utterance)
        if not match or not LINE.fullmatch(line) or not transcript.strip() or len(transcript) > 16000:
            raise ValueError(f'Invalid SLR83 index record at line {reader.line_num}')
        if utterance in seen:
            if seen[utterance] != (line,transcript):
                raise ValueError('Conflicting utterance ID')
            continue
        seen[utterance] = (line,transcript)
        yield {'schema':'gobshite.corpus-evidence.v1','corpus':'openslr-83',
               'utterance_id':utterance,'script_id':line,
               'speaker_id':'slr83-' + utterance.rsplit('_',1)[0],
               'region_label':REGIONS[match['region']], 'transcript':transcript,
               'material_kind':'scripted-read-speech','review':'pending',
               'training_eligible':False,'dialect':None,
               'provenance':{'source_url':SLR83_URL,'license':'CC-BY-SA-4.0',
                             'license_url':SLR83_LICENSE,'attribution':ATTRIBUTION,
                             'license_status':'publisher-declared; review required',
                             'source_family':'slr83-script:' + line}}


def import_slr83(index: Path, output: Path, *, acknowledge_license=False):
    if not acknowledge_license:
        raise PermissionError('Review the publisher licence and attribution requirements first; pass --acknowledge-license')
    if index.resolve() == output.resolve() or output.exists():
        raise FileExistsError('Choose a new output file')
    with index.open('rb') as stream:
        data = stream.read(MAX_INDEX+1)
    if len(data)>MAX_INDEX:
        raise ValueError('Corpus index exceeds bounded size')
    rows = list(slr83_rows(data))
    if not rows:
        raise ValueError('No corpus utterances')
    fingerprint = hashlib.sha256(data).hexdigest()
    for row in rows:
        row['provenance']['index_sha256'] = fingerprint
    write_jsonl(output,rows)
    counts=Counter(r['region_label'] for r in rows)
    return {'corpus':'openslr-83','utterances':len(rows),
            'distinct_scripts':len({r['script_id'] for r in rows}),
            'pseudonymous_speakers':len({r['speaker_id'] for r in rows}),
            'regions':dict(sorted(counts.items())),
            'index_sha256':fingerprint,'output':str(output),
            'training_pairs_created':0,'audio_downloaded':False,
            'next_action':'review-scripted-evidence-and-speaker-attribution; do not assume local dialect from broad accent category'}
