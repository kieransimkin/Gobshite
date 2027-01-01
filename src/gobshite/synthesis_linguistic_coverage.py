"""Bounded, provisional linguistic targets for permissioned discovery queues."""
from collections import Counter, defaultdict
import json
import math
import re
import time

from . import synthesis_qualification as q
from .synthesis_shared import normalize_word

MAX_SCAN = 32
MAX_BYTES = 8*1024**2
IDENT = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


def targets(value, regions):
    if not isinstance(value, dict) or not value or not set(value) <= set(regions):
        raise ValueError('Invalid linguistic target regions')
    total = 0
    for region, entries in value.items():
        if not isinstance(entries, dict) or not 1 <= len(entries) <= 32:
            raise ValueError('Bound linguistic target inventory')
        total += len(entries)
        for ident, item in entries.items():
            if (not isinstance(ident, str) or not IDENT.fullmatch(ident)
                    or not isinstance(item, dict) or set(item) != {'kind','tokens','min_clips'}
                    or item['kind'] not in ('phrase','phones','word-phones','word-phones-exact','pitch-rise','pitch-fall')
                    or type(item['min_clips']) is not int or not 1 <= item['min_clips'] <= 100
                    or not isinstance(item['tokens'], list)):
                raise ValueError('Invalid linguistic target')
            tokens = item['tokens']
            if item['kind'].startswith('pitch-'):
                if tokens:
                    raise ValueError('Pitch targets do not take tokens')
            elif (not 1 <= len(tokens) <= 8 or any(not isinstance(t,str) or not 1 <= len(t) <= 64
                   or any(c.isspace() or ord(c)<32 for c in t) for t in tokens)
                  or (item['kind']=='phrase' and any(normalize_word(t)!=t for t in tokens))
                  or (item['kind'] in ('word-phones','word-phones-exact') and (len(tokens)<2 or normalize_word(tokens[0])!=tokens[0]))):
                raise ValueError('Require explicit normalized word/phone tokens')
    if total > 128:
        raise ValueError('Too many linguistic targets')
    return value


def finite(v, low, high):
    return type(v) in (int,float) and math.isfinite(v) and low <= v <= high


def cluster(intervals, a, b):
    cursor = a
    speaker = None
    for row in intervals:
        lo, hi = max(a,row['start']), min(b,row['end'])
        if lo >= hi:
            continue
        ids = row.get('speakers')
        if (lo != cursor or row.get('activity') != 'single-cluster-detected'
                or not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]
                or (speaker is not None and ids[0]!=speaker)):
            return None
        speaker = ids[0]
        cursor = hi
    return speaker if cursor == b else None


def features(obs, entries, *, include_opportunities=False):
    """One hit per target per clip; never imply verified words, phones or emotion."""
    rate, start, end = obs['rate'], obs['start'], obs['end']
    asr, diar = obs.get('asr'), obs.get('diarization')
    if not isinstance(asr,dict) or asr.get('flags') != [] or not isinstance(diar,dict):
        return (set(),{}) if include_opportunities else set()
    intervals, words = diar.get('intervals'), asr.get('words')
    if not isinstance(intervals,list) or len(intervals)>8000 or not isinstance(words,list) or len(words)>300:
        raise ValueError('Unbounded linguistic evidence')
    safe = []
    cursor = start
    for w in words:
        a,b = w['start'],w['end']
        if type(a) is not int or type(b) is not int or not cursor <= a < b <= end:
            return (set(),{}) if include_opportunities else set()
        cursor = b
        ok = (w.get('inside_core') is True and w.get('touches_block_edge') is False
              and finite(w.get('confidence'),.8,1) and isinstance(w.get('text'),str)
              and len(w['text'])<=128 and cluster(intervals,a,b) is not None)
        safe.append((a,b,normalize_word(w['text']).replace('’', "'")) if ok else None)
    safe_words = {(w[0],w[1]):w[2] for w in safe if w is not None}
    safe_ranges = set(safe_words)
    phones = obs.get('phones') or {}
    phone_rows = phones.get('words',[])
    pitch = (obs.get('pitch') or {}).get('frames',[])
    if len(phone_rows)>300 or len(pitch)>10000:
        raise ValueError('Unbounded acoustic evidence')
    from .synthesis_phonetic_leads import word_evidence
    found, opportunities = word_evidence(entries,safe_words,phone_rows)
    from .synthesis_prosodic_leads import evidence as pitch_evidence
    pitch_hits,pitch_leads=pitch_evidence(entries,safe_ranges,pitch,rate)
    found.update(pitch_hits)
    opportunities.update(pitch_leads)
    for ident,item in entries.items():
        kind, tokens = item['kind'],item['tokens']
        n = len(tokens)
        if kind == 'phrase':
            for i in range(len(safe)-n+1):
                group = safe[i:i+n]
                if (all(w is not None for w in group) and [w[2] for w in group]==[t.replace('’', "'") for t in tokens]
                        and all(y[0]-x[1]<=rate/4 for x,y in zip(group,group[1:]))
                        and cluster(intervals,group[0][0],group[-1][1]) is not None):
                    found.add(ident); break
        elif kind in ('word-phones','word-phones-exact'):
            continue  # handled by word_evidence on the same safe-word scope
        elif kind == 'phones':
            for row in phone_rows:
                seq = row.get('greedy_phones',[])
                if ((row['start'],row['end']) in safe_ranges and isinstance(seq,list) and len(seq)<=1500
                        and any(seq[i:i+n]==tokens for i in range(len(seq)-n+1))):
                    found.add(ident); break
        else:
            continue  # pitch probes handled once by pitch_evidence
    return (found,opportunities) if include_opportunities else found


def scan(db, entries, pin, grant_pin, *, include_candidates=False):
    """Read bounded private receipts, verify metadata pins; never load PCM or expose text."""
    counts = Counter({ident:0 for ident in entries})
    opportunities = Counter()
    prosodic = Counter()
    timing_counts=defaultdict(Counter)
    vowel_counts=defaultdict(Counter)
    cue_counts=[0]*8
    cue_clips=cue_groups=0
    from . import synthesis_relative_vowel_cues as cues
    from . import synthesis_vowel_occupancy as vowel
    from . import synthesis_word_timing as timing
    now = time.time()
    rows = db.execute('''SELECT clips.id, length(CAST(clips.body AS BLOB)),
        length(CAST(analyses.body AS BLOB)) FROM clips JOIN analyses ON clips.id=analyses.clip_id
        WHERE clips.expires>? ORDER BY clips.expires,clips.id LIMIT ?''',(now,MAX_SCAN+1)).fetchall()
    scanned = used = 0
    candidates = []
    for key, size, size2 in rows[:MAX_SCAN]:
        if not 0<size<=MAX_BYTES or not 0<size2<=4*1024**2 or used+size+size2>MAX_BYTES:
            break
        used += size+size2
        body, pcm_size, expiry, raw, actual_pin, sha = db.execute('''SELECT clips.body,length(clips.pcm),
            clips.expires,analyses.body,analyses.pin,analyses.sha256 FROM clips JOIN analyses
            ON clips.id=analyses.clip_id WHERE clips.id=?''',(key,)).fetchone()
        record, receipt = json.loads(body), json.loads(raw)
        src = record['source']; obs = receipt['observation']
        start,end = record['start'],record['end']
        expected = {'session':src['session'],'rate':src['rate'],'channels':src['channels'],
                    'start':start,'end':end,'core_start':start,'core_end':end,'native_pcm_sha256':record['pcm_sha256']}
        if (q.digest(record)!=key or q.digest(receipt)!=sha or actual_pin!=pin
                or receipt.get('schema')!='gobshite.synthesis-discovery-analysis.v1'
                or receipt.get('discovery_id')!=key or receipt.get('analysis_policy_sha256')!=pin
                or receipt.get('collection_permission_sha256')!=grant_pin or record.get('collection_permission_sha256')!=grant_pin
                or receipt.get('expires_epoch')!=expiry or expiry<=time.time()
                or receipt.get('training_authorized') is not False or record.get('training_eligible') is not False
                or obs.get('schema')!='gobshite.synthesis-acoustic-evidence.v1' or obs.get('training_eligible') is not False
                or any(obs.get(k)!=v for k,v in expected.items()) or pcm_size!=(end-start)*src['channels']*2):
            raise ValueError('Linguistic receipt binding mismatch')
        for name in ('asr','diarization','phones'):
            part = obs.get(name)
            if part is not None and (part.get('native_pcm_sha256')!=expected['native_pcm_sha256']
                    or part.get('session')!=src['session'] or part.get('native_start')!=start
                    or part.get('native_end')!=end or part.get('analysis_wav_sha256')!=obs['analysis']['wav_sha256']):
                raise ValueError('Linguistic observation provenance mismatch')
        if obs.get('pitch') is not None and obs['pitch'].get('provenance', {}).get('crop_sha256')!=obs['analysis']['wav_sha256']:
            raise ValueError('Linguistic pitch provenance mismatch')
        hits, leads = features(obs,entries,include_opportunities=True)
        from .synthesis_prosodic_leads import KINDS as PITCH_KINDS
        pitch_leads={k:v for k,v in leads.items() if entries[k]['kind'] in PITCH_KINDS}
        leads={k:v for k,v in leads.items() if k not in pitch_leads}
        counts.update(hits); opportunities.update(leads.keys()); prosodic.update(pitch_leads.keys()); scanned += 1
        word_timing=timing.describe(obs)
        timing_bins=timing.bins(word_timing)
        for field,value in timing_bins.items():
            timing_counts[field][value]+=1
        occupancy=vowel.describe(obs,cluster=cluster)
        relative=cues.describe(obs,vowel.observed_words(obs,cluster=cluster)) if occupancy else None
        if cues.valid(relative):
            cue_clips+=1
            cue_groups+=relative['comparable_groups']
            cue_counts=[a+b for a,b in zip(cue_counts,relative['cue_counts'])]
        occupancy_bins=vowel.bins(occupancy)
        for field,value in occupancy_bins.items():
            vowel_counts[field][value]+=1
        if include_candidates:
            from .synthesis_review_diversity import hints
            candidate = {'discovery_id':key,'analysis_sha256':sha,
                'analysis_policy_sha256':pin,'collection_permission_sha256':grant_pin,
                'expires_epoch':expiry,'target_hits':sorted(hits),
                'duration_seconds':(end-start)/src['rate']}
            if leads:
                candidate['phonetic_opportunities'] = leads
            if pitch_leads:
                candidate['prosodic_opportunities'] = pitch_leads
            if timing_bins:
                candidate['word_timing'] = word_timing
            if occupancy_bins:
                candidate['vowel_occupancy'] = occupancy
            if cues.valid(relative):
                candidate['relative_vowel_cues'] = relative
            if record.get('context'):
                from .synthesis_ingestion_evidence import describe
                candidate['context_hints'] = hints(record)
                candidate['acoustic_descriptors'] = describe(obs)
            candidates.append(candidate)
    result = {'scanned_clips':scanned,'truncated':len(rows)>scanned,'hits':dict(counts)}
    if opportunities:
        result['phonetic_opportunities'] = dict(opportunities)
    if prosodic:
        result['prosodic_opportunities'] = dict(prosodic)
    if timing_counts:
        result['word_timing_coverage']={k:dict(v) for k,v in sorted(timing_counts.items())}
    if vowel_counts:
        result['vowel_occupancy_coverage']={k:dict(v) for k,v in sorted(vowel_counts.items())}
    if cue_clips:
        result['relative_vowel_cue_coverage']={'schema':cues.SCHEMA,'evidence':cues.EVIDENCE,
            'measured_clips':cue_clips,'comparable_groups':cue_groups,
            'words':sum(cue_counts),'cue_counts':cue_counts}
    if include_candidates:
        result['candidates'] = candidates
    return result
