"""Descriptive contrast against a local reference, not a dialect classifier."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from .corpus_discovery import BOUNDARY, PATTERNS, discover, read_evidence, MAX_TOKENS
from .corpus_index import SLR83_URL, UTTERANCE, LINE, REGIONS
from .dataset import write_jsonl
from .spontaneous_corpus import tokens, TERMS, CORPUS, RELEASE, ENGLISH_CORPUS, ENGLISH_URL

MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 30000


def reference_rows(path):
    """Read a publisher-index import. Collapse repeated *text*, not accents."""
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        raise ValueError('Reference inventory too large')
    seen, scripts = {}, {}
    index_hash = None
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row,dict):
            raise ValueError('Expected reference object')
        p = row.get('provenance',{})
        ident, script, transcript = (row.get(k) for k in ('utterance_id','script_id','transcript'))
        match = UTTERANCE.fullmatch(ident) if isinstance(ident,str) else None
        if (row.get('schema') != 'gobshite.corpus-evidence.v1' or row.get('corpus') != 'openslr-83'
                or row.get('material_kind') != 'scripted-read-speech' or row.get('training_eligible') is not False
                or not isinstance(p,dict) or p.get('source_url') != SLR83_URL
                or p.get('license') != 'CC-BY-SA-4.0' or not match
                or not isinstance(script,str) or not LINE.fullmatch(script)
                or not isinstance(transcript,str) or not transcript.strip() or len(transcript)>16000
                or row.get('region_label') != REGIONS[match['region']]
                or not isinstance(p.get('index_sha256'),str) or not re.fullmatch('[0-9a-f]{64}',p['index_sha256'])):
            raise ValueError('Invalid OpenSLR 83 research inventory row')
        if index_hash is not None and p['index_sha256'] != index_hash:
            raise ValueError('Mixed reference index versions')
        index_hash = p['index_sha256']
        if ident in seen:
            if seen[ident] != row:
                raise ValueError('Conflicting duplicate utterance')
            continue
        seen[ident]=row
        if len(seen)>MAX_ROWS:
            raise ValueError('Reference row limit exceeded')
        # Include all published regional categories, but count scripts once.
        # Different transcriptions of a script remain distinct normalized forms.
        key = tuple(tokens(transcript))
        if key:
            scripts.setdefault(script,set()).add(key)
    if not scripts:
        raise ValueError('Empty reference text')
    # Deterministic representative per normalized token sequence. The original
    # punctuation of the first occurrence must not depend on input ordering.
    texts = {}
    for row in sorted(seen.values(),key=lambda r:r['utterance_id']):
        key=tokens(row['transcript'])
        if key:
            texts.setdefault(key,row['transcript'])
    if sum(len(key) for key in texts)>MAX_TOKENS:
        raise ValueError('Reference exceeds bounded token budget')
    return list(texts.values()), {'inventory_utterances':len(seen),
              'script_ids':len(scripts),'distinct_normalized_texts':len(texts),
              'index_sha256':index_hash,'evidence_sha256':hashlib.sha256(data).hexdigest(),
              'material_kind':'scripted-read-speech','source_url':SLR83_URL}


def counts(texts, targets):
    """Count matched n-grams with correct order-specific exposure."""
    ngrams, patterns, opportunities = Counter(), Counter(), Counter()
    compiled = {k:re.compile(v[0],re.I) for k,v in PATTERNS.items()}
    for text in texts:
        for sentence in BOUNDARY.split(text):
            seq=tokens(sentence)
            for n in range(1,5):
                opportunities[n]+=max(0,len(seq)-n+1)
                for i in range(len(seq)-n+1):
                    phrase=seq[i:i+n]
                    if phrase in targets:
                        ngrams[phrase]+=1
        for key,pattern in compiled.items():
            patterns[key]+=len(pattern.findall(text))
        if opportunities[1]>MAX_TOKENS:
            raise ValueError('Comparison exceeds bounded token budget')
    return ngrams,patterns,opportunities


def contrast(a,b,na,nb):
    if not 0<=a<=na or not 0<=b<=nb or not na or not nb:
        return None
    # Add-half smoothing makes absence finite; raw counts remain visible.
    # This is a descriptive effect size, not a significance test.
    return {'target_count':a,'reference_count':b,
            'target_opportunities':na,'reference_opportunities':nb,
            'target_per_million':round(1e6*a/na,3),
            'reference_per_million':round(1e6*b/nb,3),
            'smoothed_log2_rate_ratio':round(math.log2(((a+.5)/(na+1))/((b+.5)/(nb+1))),4),
            'absent_in_reference':b==0}


def balanced_rates(rows, targets, *, grouping='speaker_id'):
    """Equal weight for groups with nonzero exposure at each phrase order.

    Rates are descriptive, not independent observations or matched topics.
    No group IDs or individual counts leave this function.
    """
    if grouping not in ('speaker_id','prompt'):
        raise ValueError('Invalid grouping')
    groups = defaultdict(list)
    for row in rows:
        key = row['speaker_id'] if grouping=='speaker_id' else row['provenance']['source_family']
        groups[key].append(row['transcript'])
    sums, grammar_sums, denominators = Counter(), Counter(), Counter()
    for texts in groups.values():
        phrases, patterns, exposure = counts(texts,targets)
        for n,size in exposure.items():
            if size:
                denominators[n] += 1
        for phrase,count in phrases.items():
            sums[phrase] += count/exposure[len(phrase)]
        if exposure[1]:
            for pattern,count in patterns.items():
                grammar_sums[pattern] += count/exposure[1]
    return ({p:round(1e6*sums[p]/denominators[len(p)],3)
             for p in targets if denominators[len(p)]},
            {p:round(1e6*grammar_sums[p]/denominators[1],3)
             for p in PATTERNS if denominators[1]},
            dict(denominators))


def compare(target,reference,output,*,min_speakers=2,min_clips=3,max_leads=200,
            reference_kind='scripted'):
    if type(max_leads) is not int or not 1<=max_leads<=2000:
        raise ValueError('Invalid report limit')
    target,reference,output=map(Path,(target,reference,output))
    target,reference=target.resolve(strict=True),reference.resolve(strict=True)
    output=output.resolve()
    if output.exists() or target.is_relative_to(output) or reference.is_relative_to(output):
        raise FileExistsError('Choose a new output directory outside source inventories')
    rows, target_hash=read_evidence(target)
    if reference_kind == 'scripted':
        ref,meta=reference_rows(reference)
        ref_rows=None
    elif reference_kind == 'spontaneous':
        ref_rows,ref_hash=read_evidence(reference,language='english')
        ref=[r['transcript'] for r in ref_rows]
        meta={'corpus':ENGLISH_CORPUS,'release':RELEASE,'source_url':ENGLISH_URL,
              'material_kind':'spontaneous-response','reference_clips':len(ref_rows),
              'speaker_groups':len({r['speaker_id'] for r in ref_rows}),
              'prompt_groups':len({r['provenance']['source_family'] for r in ref_rows}),
              'evidence_sha256':ref_hash,'reference_scope':'global English; UK accent not established'}
    else:
        raise ValueError('Unknown reference kind')
    # Contrast a bounded recurrence-ranked candidate pool before limiting the final report.
    leads,grammar,_=discover(rows,min_speakers=min_speakers,min_clips=min_clips,max_leads=2000)
    targets={tokens(r['expression']) for r in leads}
    targets.update(tokens(t) for t in TERMS)
    target_counts,target_patterns,target_exposure=counts([r['transcript'] for r in rows],targets)
    ref_counts,ref_patterns,ref_exposure=counts(ref,targets)
    balance = {}
    exposures = {}
    if ref_rows is not None:
        for group in ('speaker_id','prompt'):
            ta,tg,tn=balanced_rates(rows,targets,grouping=group)
            ra,rg,rn=balanced_rates(ref_rows,targets,grouping=group)
            name='speaker' if group=='speaker_id' else 'prompt'
            balance[name]=(ta,tg,ra,rg)
            exposures[name]={'target':tn,'reference':rn}
    def balanced_fields(key, grammar=False):
        result={}
        for name,(ta,tg,ra,rg) in balance.items():
            a,b=(tg,rg) if grammar else (ta,ra)
            result[name+'_balanced_target_per_million']=a.get(key)
            result[name+'_balanced_reference_per_million']=b.get(key)
        return result
    results=[]
    for row in leads:
        phrase=tokens(row['expression'])
        effect=contrast(target_counts[phrase],ref_counts[phrase],target_exposure[len(phrase)],ref_exposure[len(phrase)])
        if effect is not None:
            results.append({**row,**effect,'contrast_status':'review-lead',
                            'comparison_kind':'spontaneous-versus-'+reference_kind, **balanced_fields(phrase)})
    results.sort(key=lambda r:(-r['smoothed_log2_rate_ratio'],-r['speaker_groups'],-r['clips'],r['expression']))
    known=[]
    for term in TERMS:
        phrase=tokens(term)
        if target_counts[phrase]:
            effect=contrast(target_counts[phrase],ref_counts[phrase],target_exposure[len(phrase)],ref_exposure[len(phrase)])
            if effect:
                known.append({'expression':term,**effect,**balanced_fields(phrase),'review':'pending','training_eligible':False})
    grammar_out=[]
    for row in grammar:
        key=row['pattern']
        effect=contrast(target_patterns[key],ref_patterns[key],target_exposure[1],ref_exposure[1])
        if effect:
            grammar_out.append({**row,**effect,**balanced_fields(key,grammar=True),'denominator':'word tokens'})
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    write_jsonl(output/'contrastive-expressions.jsonl',results[:max_leads])
    write_jsonl(output/'known-expression-contrast.jsonl',known)
    write_jsonl(output/'grammar-contrast.jsonl',grammar_out)
    summary={'schema':'gobshite.corpus-contrast.v1','target_corpus':CORPUS,'target_release':RELEASE,
             'target_evidence_sha256':target_hash,'target_clips':len(rows),
             'target_speaker_groups':len({r['speaker_id'] for r in rows}),
             'reference':meta,'reference_kind':reference_kind,'balanced_group_exposure':exposures,'target_tokens':target_exposure[1],'reference_tokens':ref_exposure[1],
             'candidate_pool':len(leads),'expression_leads':min(max_leads,len(results)),
             'thresholds':{'min_speakers':min_speakers,'min_clips':min_clips,'max_leads':max_leads},
             'target_ngram_opportunities':dict(target_exposure),'reference_ngram_opportunities':dict(ref_exposure),
             'known_expression_leads':len(known),'grammar_leads':len(grammar_out),
             'training_pairs_created':0,'output':str(output),
             'limitations':[('Reference is deduplicated scripted read speech, not matched spontaneous Standard British English.'
                             if ref_rows is None else 'Reference is global spontaneous English, not a verified British or topic-matched control.'),
                            'Balanced rates weight groups equally within each corpus; prompts and speakers are not matched across corpora.',
                            'Topic, genre, spelling, speaker and transcription effects are confounded.',
                            'Smoothed rate ratios are descriptive; zero reference matches do not establish dialect exclusivity.',
                            'The candidate pool is capped at 2000 by recurrence ranking before contrast.',
                            'No automatic dialect attribution, significance claim, lexicon activation or training permission.']}
    write_jsonl(output/'summary.jsonl',[summary])
    return summary
