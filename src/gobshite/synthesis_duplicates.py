"""Private, bounded recording-reuse audit for reviewed synthesis corpora.

StemLab owns the DSP. This module compares exact registry audio and the entire
pinned evaluation cohort, and retains only source digests and match evidence.
It is not an identity check or proof of acoustic independence.
"""
from __future__ import annotations

import json
from pathlib import Path
import wave

from . import synthesis_qualification as q
from .synthesis_audio import activity, wav_info
from .synthesis_corpus import Corpus, sha_bytes

SCHEMA = 'gobshite.synthesis-reuse-audit.v1'
HELDOUT = 'gobshite.synthesis-reuse-heldout.v1'
PROTOCOL = 'stemlab-recording-reuse-v1'
MAX_TARGETS = 32
MAX_REFERENCES = 200
MAX_COMPARISONS = 2500


def _api():
    try:
        from stemlab import recording_fingerprint
    except ImportError as exc:
        raise ImportError('Install an official StemLab release with recording reuse screening') from exc
    if recording_fingerprint.PROTOCOL != PROTOCOL:
        raise RuntimeError('Unsupported StemLab recording fingerprint protocol')
    return recording_fingerprint


def _ids(values, limit, *, empty=False):
    if (not isinstance(values,list) or not (0 if empty else 1)<=len(values)<=limit
            or len(set(values))!=len(values)):
        raise ValueError('Require bounded unique corpus clip identifiers')
    return sorted(q.sha(value) for value in values)


def _regular(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError('Use an absolute regular private file')
    return path


def heldout_inventory(path, qualification, pin):
    """Require every evaluation block, with exact PCM and group identity."""
    path = _regular(path)
    if path.stat().st_size > 2*1024**2:
        raise ValueError('Bound held-out reuse inventory')
    raw = path.read_bytes()
    data = json.loads(raw)
    if (not isinstance(data,dict) or set(data)!={'schema','qualification_sha256','cases'}
            or data['schema']!=HELDOUT or data['qualification_sha256']!=pin
            or not isinstance(data['cases'],list) or not 1<=len(data['cases'])<=q.MAX_CASES):
        raise ValueError('Invalid held-out reuse inventory')
    expected = {(r['pcm_sha256'], r['group_sha256']) for r in qualification['outcomes']}
    seen = set()
    rows = []
    for row in data['cases']:
        if (not isinstance(row,dict) or set(row)!={'audio','pcm_sha256','group_sha256','rate','channels'}
                or not isinstance(row['audio'],str) or not row['audio'] or '\\' in row['audio']
                or ':' in row['audio']):
            raise ValueError('Invalid held-out WAV binding')
        identity = q.sha(row['pcm_sha256']), q.sha(row['group_sha256'])
        if identity in seen or identity not in expected:
            raise ValueError('Duplicate or unrelated evaluation audio')
        relative = Path(row['audio'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Keep evaluation WAV inside private inventory directory')
        wav = path.parent
        for part in relative.parts:
            wav = wav/part
            if wav.is_symlink() or wav.is_junction():
                raise ValueError('Evaluation WAV paths cannot contain links')
        _regular(wav)
        if not wav.resolve().is_relative_to(path.parent.resolve()):
            raise ValueError('Evaluation WAV outside private inventory directory')
        if (type(row['rate']) is not int or not 8000<=row['rate']<=96000
                or type(row['channels']) is not int or row['channels'] not in (1,2)):
            raise ValueError('Invalid evaluation native audio format')
        rows.append((wav,row))
        seen.add(identity)
    if seen!=expected:
        raise ValueError('Incomplete held-out reuse inventory')
    return sorted(rows,key=lambda r:r[1]['pcm_sha256']),sha_bytes(raw)


def _heldout_pcm(path,row):
    rate,channels,frames = wav_info(path)
    if (rate,channels)!=(row['rate'],row['channels']):
        raise ValueError('Held-out WAV native format changed')
    with wave.open(str(path),'rb') as f:
        if (f.getframerate(),f.getnchannels(),f.getsampwidth(),f.getnframes())!=(rate,channels,2,frames):
            raise ValueError('Held-out WAV header changed')
        pcm=f.readframes(frames)
    if len(pcm)!=frames*channels*2 or sha_bytes(pcm)!=row['pcm_sha256']:
        raise ValueError('Held-out WAV PCM changed')
    return pcm,rate,channels


def _clip(db, key, qualification, pin):
    row=db.execute('SELECT * FROM clips WHERE id=?',(key,)).fetchone()
    if row is None or row['decision'] not in ('pending','approved'):
        raise PermissionError('Require a retained pending or approved clip')
    body=json.loads(row['body'])
    pcm=row['pcm']
    if (q.digest(body)!=key or sha_bytes(pcm)!=body['pcm_sha256']
            or row['pcm_sha256']!=body['pcm_sha256'] or row['grant_id']!=body['grant_id']):
        raise ValueError('Registry clip changed')
    grant=Corpus._active(db,row['grant_id'])
    src,c=body['source'],body['candidate']
    if (grant['source_pcm_sha256']!=src['pcm_sha256'] or grant['group_sha256']!=body['group_sha256']
            or grant['capture_receipt_sha256']!=body['context']['origin']['capture_receipt_sha256']
            or body['qualification_sha256']!=pin or len(pcm)!=(c['end']-c['start'])*src['channels']*2):
        raise PermissionError('Clip source, grant or qualification differs')
    q.check(qualification,pipeline_sha256=body['pipeline_sha256'],expected_sha256=pin,
            pcm_sha256=src['pcm_sha256'],group_sha256=body['group_sha256'])
    return {'id':key,'pcm_sha256':body['pcm_sha256'],'group_sha256':body['group_sha256']},pcm,src['rate'],src['channels']


def audit(corpus, target_ids, reference_ids, heldout_manifest, *, qualification_report,
          qualification_sha256, progress=None):
    """Compare selected clips, explicit existing clips, and all evaluation WAVs.

    The caller must provide a complete comparison cohort (batch where needed).
    Keep the report private; it contains only digests, counts and match ranges.
    No persistent spectral fingerprints, audio, text, or speaker embeddings.
    """
    if not isinstance(corpus,Corpus):
        raise ValueError('Require originating corpus registry')
    targets=_ids(target_ids,MAX_TARGETS)
    references=_ids(reference_ids,MAX_REFERENCES,empty=True)
    if set(targets)&set(references):
        raise ValueError('Use disjoint target and reference IDs')
    pin=q.sha(qualification_sha256)
    if q.digest(qualification_report)!=pin:
        raise PermissionError('Qualification digest differs')
    heldout,inventory_sha=heldout_inventory(heldout_manifest,qualification_report,pin)
    pair_count=len(targets)*(len(targets)-1)//2 + len(targets)*(len(references)+len(heldout))
    if pair_count>MAX_COMPARISONS:
        raise ValueError('Reuse audit exceeds comparison budget; use smaller target batches')
    api=_api()
    prepared=[]
    reference_meta=[]
    findings=[]
    counts={'suspected-reuse':0,'no-match-detected':0,'inconclusive':0}

    def comparison(left,right,right_kind):
        lmeta,lfp=left
        rmeta,rfp=right
        if lmeta['pcm_sha256']==rmeta['pcm_sha256']:
            result={'status':'suspected-reuse','agreement':1.,'exact_pcm':True}
        else:
            result=api.compare(lfp,rfp)
        status=result['status']
        counts[status]+=1
        if status!='no-match-detected':
            findings.append({'target_id':lmeta['id'],'reference_kind':right_kind,
                             'reference_id':rmeta['id'],'result':result})

    with activity('Screening corpus recording reuse against pinned evaluation audio',progress):
        for key in targets:
            with corpus.tx() as db:
                meta,pcm,rate,channels=_clip(db,key,qualification_report,pin)
            item=(meta,api.fingerprint(pcm,rate,channels))
            for other in prepared:
                comparison(item,other,'corpus')
            prepared.append(item)
        for key in references:
            with corpus.tx() as db:
                meta,pcm,rate,channels=_clip(db,key,qualification_report,pin)
            other=(meta,api.fingerprint(pcm,rate,channels))
            reference_meta.append(meta)
            for item in prepared:
                comparison(item,other,'corpus')
        for index,(wav,row) in enumerate(heldout,1):
            pcm,rate,channels=_heldout_pcm(wav,row)
            other=({'id':row['pcm_sha256'],'pcm_sha256':row['pcm_sha256']},api.fingerprint(pcm,rate,channels))
            for item in prepared:
                comparison(item,other,'heldout')
            if progress is not None and index%10==0:
                progress(f'Screened evaluation recordings: {index}/{len(heldout)}')
        if sha_bytes(Path(heldout_manifest).read_bytes())!=inventory_sha or q.digest(qualification_report)!=pin:
            raise ValueError('Reuse audit inputs changed')
        # Do not hold a SQLite writer lock through expensive FFT scans. Recheck
        # all current grants and immutable clip identities before reporting.
        with corpus.tx() as db:
            for key in targets+references:
                _clip(db,key,qualification_report,pin)
    if sum(counts.values())!=pair_count:
        raise ValueError('Incomplete reuse audit')
    return {'schema':SCHEMA,'protocol':PROTOCOL,'qualification_sha256':pin,
            'heldout_inventory_sha256':inventory_sha,'heldout_cases':len(heldout),
            'targets':[v for v,_ in prepared],'references':reference_meta,
            'comparisons':pair_count,'counts':counts,'findings':findings,
            'requires_human_review':bool(findings),'training_authorized':False}


def handoff(report, *, expected_sha256, ids, qualification_report, qualification_sha256,
            inconclusive_review_evidence=None):
    """Check a pinned audit before an explicitly screened export.

    Suspected reuse is a hard stop. Inconclusive pairs require separate human
    review of their independence, recorded only by evidence hash. A clear
    audit is neither training permission nor a real-world qualification.
    """
    pin=q.sha(qualification_sha256)
    expected_sha256=q.sha(expected_sha256)
    targets=_ids(ids,MAX_TARGETS)
    if (not isinstance(report,dict) or report.get('schema')!=SCHEMA or report.get('protocol')!=PROTOCOL
            or report.get('qualification_sha256')!=pin or q.digest(qualification_report)!=pin
            or q.digest(report)!=expected_sha256 or report.get('training_authorized') is not False):
        raise PermissionError('Reuse audit or qualification pin differs')
    q.sha(report['heldout_inventory_sha256'])
    def metadata(rows,limit):
        if not isinstance(rows,list) or len(rows)>limit:
            raise ValueError('Invalid reuse audit metadata')
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'id','pcm_sha256','group_sha256'}:
                raise ValueError('Invalid reuse audit source binding')
            for v in row.values():
                q.sha(v)
        return _ids([row['id'] for row in rows],limit,empty=True)
    actual=metadata(report['targets'],MAX_TARGETS)
    references=metadata(report['references'],MAX_REFERENCES)
    if actual!=targets or set(targets)&set(references):
        raise PermissionError('Reuse audit does not cover exact export cohort')
    heldout={row['pcm_sha256'] for row in qualification_report['outcomes']}
    expected_pairs=len(targets)*(len(targets)-1)//2+len(targets)*(len(references)+len(heldout))
    counts=report['counts']
    if (report['heldout_cases']!=len(heldout) or report['comparisons']!=expected_pairs
            or not 0<expected_pairs<=MAX_COMPARISONS or not isinstance(counts,dict)
            or set(counts)!={'suspected-reuse','no-match-detected','inconclusive'}
            or any(type(v) is not int or v<0 for v in counts.values()) or sum(counts.values())!=expected_pairs):
        raise ValueError('Incomplete recording reuse comparison counts')
    findings=report['findings']
    if not isinstance(findings,list) or len(findings)!=counts['suspected-reuse']+counts['inconclusive']:
        raise ValueError('Incomplete reuse audit findings')
    seen=set()
    finding_counts={'suspected-reuse':0,'inconclusive':0}
    for row in findings:
        a,b,kind=row['target_id'],row['reference_id'],row['reference_kind']
        if (a not in targets or kind not in ('corpus','heldout') or a==b
                or (kind=='corpus' and b not in targets+references)
                or (kind=='heldout' and b not in heldout)):
            raise ValueError('Unexpected reuse audit pair')
        key=(kind,*sorted((a,b))) if kind=='corpus' else (kind,a,b)
        if key in seen:
            raise ValueError('Duplicate reuse audit finding')
        seen.add(key)
        status=row['result']['status']
        if status not in finding_counts:
            raise ValueError('Invalid reuse finding status')
        finding_counts[status]+=1
    if any(finding_counts[k]!=counts[k] for k in finding_counts) or report['requires_human_review'] is not bool(findings):
        raise ValueError('Inconsistent reuse findings')
    if counts['suspected-reuse']:
        raise PermissionError('Suspected recording reuse requires resolution before screened export')
    reviewed=None
    if counts['inconclusive']:
        reviewed=sha_bytes(q.attested(inconclusive_review_evidence).encode())
    elif inconclusive_review_evidence is not None:
        raise ValueError('No inconclusive pairs require manual evidence')
    return {'audit_sha256':expected_sha256,'heldout_inventory_sha256':report['heldout_inventory_sha256'],
            'heldout_cases':len(heldout),'comparisons':expected_pairs,'counts':dict(counts),
            'reference_count':len(references),'inconclusive_review_evidence_sha256':reviewed,
            'independence_verified':False}
