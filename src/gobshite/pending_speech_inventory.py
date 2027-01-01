"""Read-only cross-cohort inventory of locally audited pending speech.

Exact-byte duplicate screening, not acoustic similarity or speaker identity.
No network, model inference, registry mutation, corpus admission or training.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from . import licensed_speech_pending as cv
from . import publisher_speech_pending as publisher
from .youtube_audio import file_sha

SCHEMA = 'gobshite.pending-speech-inventory/1'
PLAN = 'gobshite.pending-speech-inventory-plan/1'
KINDS = ('common-voice', 'librivox', 'slr83', 'vctk')
MAX_COHORTS = 32


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pin(value):
    require(isinstance(value,str) and cv.HEX.fullmatch(value), 'Require SHA-256 pin')
    return value


def normalized(row, kind, cohort):
    require(row['training_eligible'] is False and row['accent_confirmed'] is False,
            'Require pending-only unconfirmed speech')
    frames, rate, passed = row['frames'], row['rate'], row['speech_gate_pass']
    require(type(frames) is int and 16000 <= frames <= 480000 and rate == 16000
            and type(passed) is bool and row['review'] == ('pending' if passed else 'held-acoustic'),
            'Invalid pending receipt')
    return dict(kind=kind,cohort=cohort,source=pin(row['source_sha256']),
                pcm=pin(row['pcm_sha256']),frames=frames,passed=passed)


def aggregate(rows):
    """Conservatively hold every record in an exact-source/PCM collision."""
    require(1 <= len(rows) <= MAX_COHORTS*64, 'Bound combined inventory')
    sources, pcms = defaultdict(list), defaultdict(list)
    for i,row in enumerate(rows):
        require(row['kind'] in KINDS, 'Unknown source kind')
        sources[row['source']].append(i)
        pcms[row['pcm']].append(i)
    collision = {i for groups in (sources,pcms) for indices in groups.values()
                 if len(indices)>1 for i in indices}
    by_kind = defaultdict(Counter)
    total = Counter()
    for i,row in enumerate(rows):
        c = Counter(records=1,frames=row['frames'])
        if row['passed']:
            c.update(pending=1,pending_frames=row['frames'])
            if i in collision:
                c.update(duplicate_pending=1,duplicate_pending_frames=row['frames'])
            else:
                c.update(distinct_pending=1,distinct_pending_frames=row['frames'])
        else:
            c.update(held_acoustic=1,held_acoustic_frames=row['frames'])
        if i in collision:
            c.update(collision_records=1)
        by_kind[row['kind']].update(c)
        total.update(c)

    def report(c):
        result = {k:c[k] for k in ('records','pending','held_acoustic',
                  'duplicate_pending','distinct_pending','collision_records')}
        result.update({k+'_seconds':c[k+'_frames']/16000 for k in
                       ('pending','held_acoustic','duplicate_pending','distinct_pending')})
        result['total_seconds']=c['frames']/16000
        return result

    return dict(schema=SCHEMA,cohorts=len({r['cohort'] for r in rows}),
        totals=report(total),by_kind={k:report(v) for k,v in sorted(by_kind.items())},
        unique_source_hashes=len(sources),unique_pcm_hashes=len(pcms),
        duplicate_source_hashes=sum(len(v)>1 for v in sources.values()),
        duplicate_pcm_hashes=sum(len(v)>1 for v in pcms.values()),
        comparison='exact source and prepared PCM SHA-256 only; no speaker or near-duplicate inference',
        formal_qualification=False,training_eligible=False)


def inventory(plan, *, on_record=None):
    require(isinstance(plan,dict) and set(plan)=={'schema','cohorts','training_eligible'}
            and plan['schema']==PLAN and plan['training_eligible'] is False,
            'Require pending inventory plan')
    cohorts=plan['cohorts']
    require(isinstance(cohorts,list) and 1<=len(cohorts)<=MAX_COHORTS,
            'Bound cohort count')
    rows,seen=[],set()
    for item in cohorts:
        kind=item['kind']
        require(kind in KINDS,'Unknown source kind')
        keys={'kind','directory','fingerprint','results_sha256'}
        keys.update({'source_root'} if kind in ('common-voice','vctk') else
                    {'combined_index'} if kind=='slr83' else set())
        require(set(item)==keys,'Unexpected cohort fields')
        directory=cv.canonical_dir(item['directory'])
        require(directory not in seen,'Duplicate cohort directory')
        seen.add(directory)
        fingerprint=pin(item['fingerprint'])
        expected=pin(item['results_sha256'])
        journal=publisher.child(directory,'results.jsonl',cv.MAX_METADATA)
        require(file_sha(journal)==expected,'Pinned results journal differs')
        if kind in ('common-voice','vctk'):
            if kind=='vctk':
                from . import vctk_speech_pending as vctk
                auditor=vctk.audit
            else:
                auditor=cv.audit
            audited=auditor(Path(item['source_root']),directory,fingerprint=fingerprint)
            with journal.open('rb') as stream:
                raw=stream.read(cv.MAX_METADATA+1)
            require(len(raw)<=cv.MAX_METADATA and hashlib.sha256(raw).hexdigest()==expected,
                    'Audited results snapshot differs')
            records=[json.loads(line) for line in raw.splitlines()]
        else:
            audited=publisher.audit(directory,kind,fingerprint=fingerprint,
                combined_index=item.get('combined_index'))
            records=audited['rows']
        require(audited['results_sha256']==expected and file_sha(journal)==expected,
                'Results changed during audit')
        require(audited['training_eligible'] is False and audited['formal_qualification'] is False
                and len(records)==audited['source_count'] and 1<=len(records)<=64,
                'Cohort audit did not account for every pending record')
        for record in records:
            item=normalized(record,kind,len(seen))
            rows.append(item)
            if on_record is not None:
                on_record(directory,record,item)
    result=aggregate(rows)
    result['plan_sha256']=cv.row_hash(plan)
    return result


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('plan',type=Path)
    args=ap.parse_args(argv)
    result=inventory(cv.read_json(args.plan))
    print(json.dumps(result,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
