"""Local descriptive corpus discovery, never automatic dialect attribution or training."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from .dataset import write_jsonl
from .spontaneous_corpus import CORPUS, RELEASE, URL, TERMS, tokens, ENGLISH_CORPUS, ENGLISH_URL

MAX_BYTES = 32 * 1024 * 1024
MAX_ROWS = 20000
MAX_TOKENS = 250000
MAX_DISTINCT_NGRAMS = 250000
BOUNDARY = re.compile(r'[.!?;:\n]+')
COMMON = set(("a an the and or but if to of in on at for with from by is are was were be been being "
              "i me my you your he she it we they them their our this that these those as so do did does "
              "have has had not no yes there here just very really can could would should will what when "
              "where who how which then than up down out about some all one two well like got get").split())
# Hypotheses for review; not automatic semantic labels or exclusive dialect markers.
PATTERNS = {
    'modal-negation': (r"\b(?:cannae|canna|couldnae|couldna|wouldnae|wouldna|shouldnae|shouldna|winnae|wunnae)\b", 'Negated modal; check scope and tense.'),
    'auxiliary-negation': (r"\b(?:dinnae|dinna|didnae|didna|doesnae|doesna|isnae|isna|wasnae|wasna|havenae|hasnae)\b", 'Negated auxiliary; check scope and tense.'),
    'negative-particle': (r"\b(?:am|is|are|was|were|be|did|do|have|has|can|could|will|would)\s+(?:nae|no)\b", 'Possible post-auxiliary negation; inspect context.'),
    'second-person-plural': (r"\b(?:youse|yous|ye\s+aw|you\s+aw)\b", 'Possible second-person plural form; check addressee.'),
    'demonstrative-form': (r"\b(?:thae|thon|yon)\b", 'Possible demonstrative or deictic form; inspect sense.'),
    'reflexive-form': (r"\b(?:mysel|masel|yoursel|yersel|himsel|hersel|oursels|themsels)\b", 'Possible reflexive form; inspect referent.'),
    'infinitive-marker': (r"\btae\s+(?:be|dae|do|go|get|see|say|mak|make|tak|take|hae|have)\b", 'Possible infinitival construction; distinguish prepositional use.'),
    'discourse-tag': (r"\b(?:dinnae|dinna|do\s+ye|dae\s+ye|ye)\s+ken\b", 'Possible discourse or knowledge construction; inspect pragmatic function.'),
}


def read_evidence(path, *, language='scots'):
    if language not in ('scots','english'):
        raise ValueError('Unsupported spontaneous corpus')
    corpus,url = (CORPUS,URL) if language=='scots' else (ENGLISH_CORPUS,ENGLISH_URL)
    path = Path(path)
    with path.open('rb') as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Evidence exceeds bounded size')
    rows, seen, total = [], {}, 0
    index_hash = None
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError('Expected evidence object')
        p = row.get('provenance', {})
        if (row.get('schema') != 'gobshite.corpus-evidence.v1' or row.get('corpus') != corpus
                or row.get('official_split') != 'train' or row.get('material_kind') != 'spontaneous-response'
                or row.get('training_eligible') is not False or p.get('source_url') != url
                or p.get('release') != RELEASE):
            raise ValueError('Expected only imported spontaneous train research evidence')
        ident, speaker, transcript = (row.get(k) for k in ('utterance_id','speaker_id','transcript'))
        digest = p.get('index_sha256')
        if (not isinstance(ident,str) or not re.fullmatch(r'[0-9]{1,32}',ident)
                or not isinstance(speaker,str) or not re.fullmatch(r'[0-9a-f]{64}',speaker)
                or not isinstance(transcript,str) or not 0<len(transcript)<=16000 or not transcript.strip()
                or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)
                or not isinstance(p.get('source_family'),str) or not p['source_family'].startswith(corpus+':prompt:')):
            raise ValueError('Invalid evidence identity or provenance')
        if index_hash is not None and digest != index_hash:
            raise ValueError('Mixed source index versions')
        index_hash = digest
        if ident in seen:
            if seen[ident] != row:
                raise ValueError('Conflicting duplicate utterance')
            continue
        seen[ident] = row
        total += len(tokens(transcript))
        if len(rows) >= MAX_ROWS or total > MAX_TOKENS:
            raise ValueError('Corpus exceeds bounded analysis budget')
        rows.append(row)
    if not rows:
        raise ValueError('No train evidence')
    return rows, hashlib.sha256(data).hexdigest()


def _stat():
    return {'occurrences':0,'clips':set(),'speakers':Counter(),'prompts':set()}


def _add(stat, row, n):
    stat['occurrences'] += n
    stat['clips'].add(row['utterance_id'])
    stat['speakers'][row['speaker_id']] += n
    stat['prompts'].add(row['provenance']['source_family'])


def _record(stat):
    return {'occurrences':stat['occurrences'], 'clips':len(stat['clips']),
            'speaker_groups':len(stat['speakers']), 'prompt_groups':len(stat['prompts']),
            'largest_speaker_share':round(max(stat['speakers'].values())/stat['occurrences'],4),
            'review':'pending','training_eligible':False,'dialect':None,
            'source_url':URL,'release':RELEASE}


def discover(rows, *, min_speakers=2, min_clips=3, max_leads=200):
    if not 1<=min_speakers<=1000 or not 1<=min_clips<=MAX_ROWS or not 1<=max_leads<=2000:
        raise ValueError('Invalid discovery thresholds')
    stats, patterns, unigram = defaultdict(_stat), defaultdict(_stat), Counter()
    from .lexicon import bundled_pack
    known = {tokens(term) for term in TERMS}
    known.update(tokens(row['expression']) for row in bundled_pack()['entries'])
    total = 0
    compiled = {k:re.compile(v[0],re.I) for k,v in PATTERNS.items()}
    for row in rows:
        per_clip = Counter()
        for sentence in BOUNDARY.split(row['transcript']):
            seq = tokens(sentence)
            unigram.update(seq)
            total += len(seq)
            for n in (1,2,3,4):
                for i in range(len(seq)-n+1):
                    phrase = seq[i:i+n]
                    if all(w in COMMON for w in phrase):
                        continue
                    per_clip[phrase] += 1
        for phrase,n in per_clip.items():
            if phrase not in stats and len(stats) >= MAX_DISTINCT_NGRAMS:
                raise ValueError('Too many distinct expressions for bounded local analysis')
            _add(stats[phrase],row,n)
        for label,pattern in compiled.items():
            n = len(pattern.findall(row['transcript']))
            if n:
                _add(patterns[label],row,n)
    candidates = []
    for phrase,s in stats.items():
        if phrase in known or len(s['speakers'])<min_speakers or len(s['clips'])<min_clips:
            continue
        # Rank repeated multiword combinations by pointwise association, not
        # by purported regional distinctiveness. Unigrams use dispersion only.
        association = (math.log2(s['occurrences']/total) -
                       sum(math.log2(unigram[w]/total) for w in phrase)) if len(phrase)>1 else 0.
        evidence = _record(s)
        score = math.log1p(evidence['speaker_groups'])*math.log1p(evidence['clips'])*(1+max(0,min(8,association)))
        candidates.append({'expression':' '.join(phrase),'token_count':len(phrase),
                           **evidence,'association':round(association,4),'ranking_score':round(score,4),
                           'status':'unreviewed-discovery','note':'Not in the seed term list or bundled lexicon; recurrence is not proof of slang, meaning or regional exclusivity.'})
    candidates.sort(key=lambda r:(-r['ranking_score'],-r['speaker_groups'],r['expression']))
    grammar = [{'pattern':key,**_record(s),'hypothesis':PATTERNS[key][1]}
               for key,s in sorted(patterns.items())
               if len(s['speakers'])>=min_speakers and len(s['clips'])>=min_clips]
    return candidates[:max_leads],grammar,total


def analyse(evidence, output, *, min_speakers=2, min_clips=3, max_leads=200):
    evidence,output=Path(evidence).resolve(strict=True),Path(output).resolve()
    if output.exists() or evidence.is_relative_to(output):
        raise FileExistsError('Choose a new output directory outside the original evidence')
    rows,hash_=read_evidence(evidence)
    leads,grammar,total=discover(rows,min_speakers=min_speakers,min_clips=min_clips,max_leads=max_leads)
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    write_jsonl(output/'discovered-expressions.jsonl',leads)
    write_jsonl(output/'grammar-leads.jsonl',grammar)
    report={'schema':'gobshite.corpus-discovery.v1','corpus':CORPUS,'release':RELEASE,
            'evidence_sha256':hash_,'clips':len(rows),'tokens':total,
            'speaker_groups':len({r['speaker_id'] for r in rows}),
            'expression_leads':len(leads),'grammar_leads':len(grammar),
            'thresholds':{'min_speakers':min_speakers,'min_clips':min_clips,'max_leads':max_leads},
            'training_pairs_created':0,'neutral_generation':'blocked: style-transfer permission not established',
            'output':str(output),'limitations':'Local research only; no comparison corpus, no automatic dialect labels, no speaker identities or excerpt locators.'}
    write_jsonl(output/'summary.jsonl',[report])
    return report
