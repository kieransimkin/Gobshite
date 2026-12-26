"""Local corpus research, not permission to train a style-transfer model."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
import hashlib
import io
from pathlib import Path
import re

from .dataset import write_jsonl

URL = 'https://mozilladatacollective.com/datasets/cmxnwsjs700gt06mnszhj6lnc'
RELEASE = 'sps-corpus-6.0-2026-12-04'
CORPUS = 'common-voice-spontaneous-scots-6'
ENGLISH_CORPUS = 'common-voice-spontaneous-english-6'
ENGLISH_URL = 'https://mozilladatacollective.com/datasets/cmxnwwbq500f707o0fs87uskh'
REQUIRED = {'client_id','audio_id','duration_ms','prompt_id','transcription','votes','language','split','quality_tags'}
MAX_BYTES = 32 * 1024 * 1024
WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
# Initial review targets, not a claim of geographic exclusivity or meaning.
TERMS = ('aye','nae','cannae','canny','canna','dinnae','dinna','ken','wee','wean','weans',
         'bairn','bairns','hoose','hame','mysel','yoursel','oot','aboot','tae','wi','whit',
         'wha','dreich','greetin','blether','braw','gonnae','no bother','right enough')


def tokens(value):
    return tuple(w.casefold().replace('’', "'") for w in WORD.findall(value))


def load_index(index, *, language='scots'):
    if language not in ('scots','english'):
        raise ValueError('Unsupported spontaneous corpus')
    corpus, url, label, languages = ((CORPUS, URL, 'Scots (broad label)', ('scots','sco'))
        if language == 'scots' else (ENGLISH_CORPUS, ENGLISH_URL, 'English (global; accent unverified)', ('english','en')))
    with Path(index).open('rb') as stream:
        data = stream.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        raise ValueError('TSV exceeds bounded size')
    index_hash = hashlib.sha256(data).hexdigest()
    reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline=''), delimiter='\t', strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not REQUIRED <= set(reader.fieldnames):
        raise ValueError('Expected documented Common Voice spontaneous speech TSV fields')
    seen = {}
    counts = Counter()
    rows = []
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError('Malformed TSV record')
        split = row['split'].strip().casefold()
        if split not in ('train','dev','test','','unassigned'):
            raise ValueError('Unknown official modelling split')
        if row['language'].strip().casefold() not in languages:
            raise ValueError('Unexpected language for selected release')
        ident = row['audio_id'].strip()
        if not re.fullmatch('[0-9]{1,32}',ident):
            raise ValueError('Invalid audio ID')
        # Duplicate split assignments must never allow holdout text into development.
        fingerprint = hashlib.sha256(repr(sorted(row.items())).encode()).hexdigest()
        if ident in seen:
            if seen[ident] != fingerprint:
                raise ValueError('Conflicting duplicate audio ID')
            continue
        seen[ident]=fingerprint
        counts[split or 'unassigned']+=1
        if split!='train':
            continue
        transcript = row['transcription']
        if not transcript.strip() or len(transcript)>16000:
            raise ValueError('Invalid train transcription')
        if not row['client_id'].strip() or not row['prompt_id'].strip():
            raise ValueError('Missing train speaker or prompt grouping')
        duration = int(row['duration_ms'])
        votes = int(row['votes'])
        if not 0 < duration <= 86400000 or votes < 0:
            raise ValueError('Invalid duration or review count')
        # Only train-assigned, transcribed clips are admitted. Publisher describes
        # these as validated; require positive votes as an extra conservative gate.
        if votes == 0:
            counts['train-skipped-no-votes']+=1
            continue
        # Keep only a corpus-local pseudonymous grouping key, no demographics
        # or original client ID. Never use it to link across datasets.
        speaker = hashlib.sha256((corpus+':'+row['client_id']).encode()).hexdigest()
        rows.append({'schema':'gobshite.corpus-evidence.v1','corpus':corpus,
                     'utterance_id':ident,'speaker_id':speaker,'region_label':label,
                     'dialect':None,'transcript':transcript,'material_kind':'spontaneous-response',
                     'review':'pending','training_eligible':False,'official_split':'train',
                     'duration_ms':duration,'validation_votes':votes,
                     'quality_tags':[x for x in row['quality_tags'].split('|') if x],
                     'provenance':{'source_url':url,'release':RELEASE,'license':'CC0-1.0',
                                   'license_status':'publisher-declared; style-transfer use not established',
                                   'source_family':corpus+':prompt:'+row['prompt_id'],
                                   'restrictions':['no speaker identification','no voice imitation','no rehosting or resharing'],
                                   'index_sha256':index_hash}})
    if not rows:
        raise ValueError('No eligible train-split transcript evidence')
    return rows,dict(sorted(counts.items())),index_hash


def expression_leads(rows):
    """Count exact contiguous token matches, never publish source excerpts."""
    targets={term:tokens(term) for term in TERMS}
    stats=defaultdict(lambda: {'occurrences':0,'clips':set(),'speakers':set()})
    for row in rows:
        seq=tokens(row['transcript'])
        for term,parts in targets.items():
            n=sum(seq[i:i+len(parts)]==parts for i in range(len(seq)-len(parts)+1))
            if n:
                stat=stats[term]
                stat['occurrences']+=n
                stat['clips'].add(row['utterance_id'])
                stat['speakers'].add(row['speaker_id'])
    return sorted(({'expression':term,'occurrences':s['occurrences'],'clips':len(s['clips']),
                    'speakers':len(s['speakers']),'status':'review-lead',
                    'dialect':None,'source_url':URL,'release':RELEASE,
                    'note':'Literal match only; sense, authenticity and local attribution require review.'}
                   for term,s in stats.items()),key=lambda x:(-x['speakers'],-x['occurrences'],x['expression']))


def import_scots(index, output, *, acknowledge_license=False):
    if not acknowledge_license:
        raise PermissionError('Read the publisher terms and acknowledge local research-only use')
    index,output=Path(index),Path(output)
    if output.resolve()==index.resolve() or output.exists():
        raise FileExistsError('Choose a new local output directory')
    rows,counts,fingerprint=load_index(index)
    leads=expression_leads(rows)
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    write_jsonl(output/'evidence.jsonl',rows)
    write_jsonl(output/'expression-leads.jsonl',leads)
    return {'corpus':CORPUS,'release':RELEASE,'official_split_counts':counts,
            'imported_train_clips':len(rows),'speakers':len({r['speaker_id'] for r in rows}),
            'duration_ms':sum(r['duration_ms'] for r in rows),'expression_leads':len(leads),
            'index_sha256':fingerprint,'output':str(output),
            'training_pairs_created':0,'holdout_transcripts_exported':0,
            'next_action':'review lexical senses and source terms; keep evidence local'}


def import_english(index, output, *, acknowledge_license=False):
    """Local reference only: no UK accent inferred, no training permission."""
    if not acknowledge_license:
        raise PermissionError('Read the publisher terms and acknowledge local research-only use')
    index, output = Path(index), Path(output)
    if output.exists() or output.resolve() == index.resolve():
        raise FileExistsError('Choose a new local output directory')
    rows, counts, fingerprint = load_index(index, language='english')
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    write_jsonl(output/'evidence.jsonl', rows)
    return {'corpus':ENGLISH_CORPUS,'release':RELEASE,'official_split_counts':counts,
            'imported_train_clips':len(rows),'speakers':len({r['speaker_id'] for r in rows}),
            'duration_ms':sum(r['duration_ms'] for r in rows),'index_sha256':fingerprint,
            'output':str(output),'training_pairs_created':0,'holdout_transcripts_exported':0,
            'reference_scope':'global English; no verified British dialect labels'}
