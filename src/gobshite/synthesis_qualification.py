"""Held-out, review-assisted synthesis candidate qualification (no training).

The receipt measures an extraction policy, not general model accuracy. It is
an operator-owned audit, not a cryptographic attestation of review or rights.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
import hashlib
import json
import math
import re

from .synthesis_audio import Block, propose_native
from .synthesis_selection import Word, Turn, Quality

PROTOCOL = 'gobshite.synthesis-review-assisted-v1'
SCHEMA = 'gobshite.synthesis-qualification.v1'
HEX = re.compile(r'[0-9a-f]{64}')
NEGATIVE = ('music', 'overlap', 'poor-quality', 'incomplete', 'non-speech')
LABELS = ('usable', *NEGATIVE)
MIN_CASES = 30
MIN_GROUPS = 10
MAX_CASES = 2000
LIMITS = {'boundary_ms':150, 'max_wer':.10, 'min_precision':.95,
          'min_recall':.60, 'max_negative_accept_rate':.05}


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,
                                     separators=(',',':'),allow_nan=False).encode()).hexdigest()


def sha(value):
    if not isinstance(value,str) or not HEX.fullmatch(value):
        raise ValueError('Expected SHA-256 binding')
    return value


def attested(value):
    if not isinstance(value,str) or not 20 <= len(value.strip()) <= 2000:
        raise ValueError('Explicit review or rights evidence required')
    return value


def source(block):
    if not isinstance(block,Block):
        raise ValueError('Expected bounded native source block')
    return {'session':block.session,'pcm_sha256':block.pcm_sha256,'rate':block.rate,
            'channels':block.channels,'start':block.start,'end':block.end,
            'core_start':block.core_start,'core_end':block.core_end}


def propose_reviewed(block, observation, review, *, pipeline_sha256):
    """Use independently reviewed intervals, never convert raw MOS/ASR into Quality.

    Review inputs are separate from the untouched held-out reference annotation.
    This is a review-assisted route, not an autonomous detector certification.
    The host owns consent, protected storage and the approved review pipeline.
    """
    src = source(block)
    sha(pipeline_sha256)
    expected = {'session':src['session'],'native_pcm_sha256':src['pcm_sha256'],
                **{k:src[k] for k in ('rate','channels','start','end','core_start','core_end')}}
    if (not isinstance(observation,dict)
            or observation.get('schema')!='gobshite.synthesis-acoustic-evidence.v1'
            or any(observation.get(k)!=v for k,v in expected.items())
            or observation.get('training_eligible') is not False):
        raise ValueError('Observation does not bind the source block')
    obs_sha = digest(observation)
    if (not isinstance(review,dict) or set(review)!={'observation_sha256','pipeline_sha256',
            'alignment_evidence','quality_evidence','turns','quality'}
            or review['observation_sha256']!=obs_sha or review['pipeline_sha256']!=pipeline_sha256):
        raise ValueError('Review does not bind the observation and extraction policy')
    attested(review['alignment_evidence']); attested(review['quality_evidence'])
    if (not isinstance(review['turns'],list) or len(review['turns'])>1000
            or not isinstance(review['quality'],list) or len(review['quality'])>20000):
        raise ValueError('Bound reviewed source intervals')
    turns=[]
    for t in review['turns']:
        if not isinstance(t,dict) or set(t)!={'start','end','speaker','words'} or not isinstance(t['words'],list) or len(t['words'])>1000:
            raise ValueError('Invalid independently reviewed turn')
        words=[]
        for w in t['words']:
            if not isinstance(w,dict) or set(w)!={'start','end','text','confidence','phones','clause_end'} or not isinstance(w['phones'],list):
                raise ValueError('Invalid independently reviewed word')
            words.append(Word(**{**w,'phones':tuple(w['phones'])}))
        # Scope anonymous IDs to this exact block, not a cross-recording identity.
        if not isinstance(t['speaker'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',t['speaker']):
            raise ValueError('Require anonymous block-local speaker labels')
        turns.append(Turn(t['start'],t['end'],t['speaker'],tuple(words)))
    qualities=[]
    for q in review['quality']:
        if not isinstance(q,dict) or set(q)!={'start','end','speech_quality','clean_background','overlap','music','clipped','bandwidth_hz','aligned'}:
            raise ValueError('Invalid independently reviewed quality interval')
        qualities.append(Quality(**q))
    selected=propose_native(block,turns,qualities,max_seconds=60.)
    # A detected overlap or high music score remains a veto even if the human
    # evidence disagrees. Missing detector streams are not qualified negatives.
    diar=observation.get('diarization'); events=observation.get('events')
    if selected and (not isinstance(diar,dict) or not isinstance(events,dict)):
        raise ValueError('Require overlap and speech/music evidence for selected clips')
    def overlaps(c,r):
        return r['start']<c.end and c.start<r['end']
    if selected:
        if (diar.get('session')!=block.session or diar.get('native_pcm_sha256')!=block.pcm_sha256
                or diar.get('native_start')!=block.start or diar.get('native_end')!=block.end
                or diar.get('native_rate')!=block.rate
                or not isinstance(observation.get('analysis'),dict)
                or diar.get('analysis_wav_sha256')!=observation['analysis'].get('wav_sha256')):
            raise ValueError('Diarization evidence does not match source')
        sha(diar['analysis_wav_sha256'])
        for stream in (diar,events):
            rows=stream.get('intervals')
            if not isinstance(rows,list) or not rows or len(rows)>20000:
                raise ValueError('Missing complete detector coverage')
            cursor=block.start
            for row in rows:
                if (type(row.get('start')) is not int or type(row.get('end')) is not int
                        or row['start']!=cursor or not cursor<row['end']<=block.end):
                    raise ValueError('Invalid detector coverage')
                cursor=row['end']
            if cursor!=block.end:
                raise ValueError('Incomplete detector coverage')
        for row in events['intervals']:
            scores=row.get('scores')
            if (not isinstance(scores,dict) or set(scores)!={'Speech','Music','Singing'}
                    or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in scores.values())):
                raise ValueError('Invalid speech event scores')
        for row in diar['intervals']:
            if row.get('activity') not in ('single-cluster-detected','overlap-detected','no-activity-detected'):
                raise ValueError('Invalid speaker activity')
        selected=[c for c in selected if not any(overlaps(c,r) and r['activity']=='overlap-detected' for r in diar['intervals'])
                  and not any(overlaps(c,r) and max(r['scores']['Music'],r['scores']['Singing'])>.05 for r in events['intervals'])]
    return {'protocol':PROTOCOL,'source':src,'pipeline_sha256':pipeline_sha256,
            'observation_sha256':obs_sha,'review_sha256':digest(review),
            'max_seconds':60.,'candidates':[asdict(c) for c in selected],
            'training_authorized':False}


def tokens(text):
    if not isinstance(text,str) or not 1<=len(text)<=16000:
        raise ValueError('Require bounded nonempty transcript')
    values=re.findall(r"[^\W_]+(?:['’][^\W_]+)*",text.casefold(),re.UNICODE)
    if not 1<=len(values)<=500:
        raise ValueError('Require bounded spoken word sequence')
    return [v.replace('’',"'") for v in values]


def word_error(reference,hypothesis):
    a,b=tokens(reference),tokens(hypothesis)
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        next_row=[i]
        for j,y in enumerate(b,1):
            next_row.append(min(row[j]+1,next_row[-1]+1,row[j-1]+(x!=y)))
        row=next_row
    return row[-1]/len(a)


def intervals(rows,src,*,candidate=False):
    if not isinstance(rows,list) or len(rows)>100:
        raise ValueError('Bound reference and proposal intervals')
    last=src['core_start']; result=[]
    for row in sorted(rows,key=lambda r:r['start']):
        a,b=row['start'],row['end']
        if (type(a) is not int or type(b) is not int or not last<=a<b<=src['core_end']
                or not 3*src['rate']<=b-a<=20*src['rate']):
            raise ValueError('Require nonoverlapping complete 3–20 second core intervals')
        if candidate and (row['source']!=src['session'] or row['rate']!=src['rate']):
            raise ValueError('Candidate belongs to a different source clock')
        tokens(row['text'])
        result.append((a,b,row['text'])); last=b
    return result


def case_outcome(block, proposal, reference):
    """Compare actual proposals to independently annotated complete utterances."""
    src=source(block)
    if (not isinstance(proposal,dict) or proposal.get('protocol')!=PROTOCOL
            or proposal.get('source')!=src or proposal.get('max_seconds')!=60.
            or proposal.get('training_authorized') is not False):
        raise ValueError('Proposal does not bind evaluation source')
    for k in ('pipeline_sha256','observation_sha256','review_sha256'):
        sha(proposal[k])
    if (not isinstance(reference,dict) or set(reference)!={'source','label','group_sha256',
            'review_evidence','rights_evidence','reference_intervals'} or reference['source']!=src
            or reference['label'] not in LABELS):
        raise ValueError('Require separately reviewed source-bound reference')
    sha(reference['group_sha256']); attested(reference['review_evidence']); attested(reference['rights_evidence'])
    expected=intervals(reference['reference_intervals'],src)
    predicted=intervals(proposal['candidates'],src,candidate=True)
    if bool(expected)!=(reference['label']=='usable'):
        raise ValueError('Reference label and complete utterances disagree')
    # Nonoverlapping ranges and a 150ms tolerance make matching unambiguous
    # at this duration floor. Never count multiple proposals for one reference.
    matched=set(); tp=0; wrong_boundary=0; wrong_text=0
    tolerance=LIMITS['boundary_ms']*src['rate']/1000
    for a,b,text in predicted:
        hits=[(i,r) for i,r in enumerate(expected) if i not in matched and abs(a-r[0])<=tolerance and abs(b-r[1])<=tolerance]
        if not hits:
            wrong_boundary+=1; continue
        i,r=hits[0]
        if word_error(r[2],text)>LIMITS['max_wer']:
            wrong_text+=1; continue
        matched.add(i); tp+=1
    return {'pcm_sha256':src['pcm_sha256'],'group_sha256':reference['group_sha256'],
            'label':reference['label'],'pipeline_sha256':proposal['pipeline_sha256'],
            'proposal_sha256':digest(proposal),'reference_sha256':digest(reference),
            'expected':len(expected),'proposed':len(predicted),'matched':tp,
            'boundary_errors':wrong_boundary,'text_errors':wrong_text}


def evaluate(outcomes,pipeline_sha256):
    sha(pipeline_sha256)
    if not isinstance(outcomes,list) or not 1<=len(outcomes)<=MAX_CASES:
        raise ValueError('Bound held-out case set')
    seen=set(); counts=Counter(); grouped=defaultdict(Counter); totals=Counter()
    for row in outcomes:
        if not isinstance(row,dict) or set(row)!={'pcm_sha256','group_sha256','label','pipeline_sha256',
                'proposal_sha256','reference_sha256','expected','proposed','matched','boundary_errors','text_errors'}:
            raise ValueError('Invalid qualification case outcome')
        for k in ('pcm_sha256','group_sha256','proposal_sha256','reference_sha256'):
            sha(row[k])
        label=row['label']; g=row['group_sha256']; h=row['pcm_sha256']
        if label not in LABELS or h in seen or row['pipeline_sha256']!=pipeline_sha256:
            raise ValueError('Duplicate, invalid or mixed-pipeline evaluation case')
        seen.add(h)
        # Groups may contain multiple classes but must not overlap the collection split.
        values=[row[k] for k in ('expected','proposed','matched','boundary_errors','text_errors')]
        if any(type(v) is not int or not 0<=v<=100 for v in values):
            raise ValueError('Invalid outcome counts')
        e,p,m,b,t=values
        if m>min(e,p) or m+b+t!=p or bool(e)!=(label=='usable'):
            raise ValueError('Inconsistent outcome counts')
        counts[label]+=1
        group=grouped[label,g]; group.update(n=1,expected=e,matched=m,accepted=int(p>0))
        totals.update(expected=e,proposed=p,matched=m,boundary_errors=b,text_errors=t)
    groups=Counter(k[0] for k in grouped)
    if any(counts[k]<MIN_CASES or groups[k]<MIN_GROUPS for k in LABELS):
        raise ValueError('Need 30 cases and 10 independent groups per label')
    precision=totals['matched']/max(1,totals['proposed'])
    recall=totals['matched']/totals['expected']
    balanced_recall=sum(v['matched']/v['expected'] for (label,_),v in grouped.items() if label=='usable')/groups['usable']
    negative={label:sum(v['accepted']/v['n'] for (k,_),v in grouped.items() if k==label)/groups[label] for label in NEGATIVE}
    micro_negative={label:sum(v['accepted'] for (k,_),v in grouped.items() if k==label)/counts[label] for label in NEGATIVE}
    passed=(precision>=LIMITS['min_precision'] and min(recall,balanced_recall)>=LIMITS['min_recall']
            and max(*negative.values(),*micro_negative.values())<=LIMITS['max_negative_accept_rate'])
    return {'cases':dict(counts),'groups':dict(groups),'totals':dict(totals),'precision':precision,
            'recall':recall,'group_balanced_recall':balanced_recall,'negative_accept_rates':micro_negative,
            'group_balanced_negative_accept_rates':negative,'passes':passed}


def qualification(outcomes,*,pipeline_sha256,independence_evidence):
    attested(independence_evidence)
    metrics=evaluate(outcomes,pipeline_sha256)
    return {'schema':SCHEMA,'protocol':PROTOCOL,'pipeline_sha256':pipeline_sha256,
            'independence_evidence_sha256':hashlib.sha256(independence_evidence.encode()).hexdigest(),
            'limits':dict(LIMITS),'outcomes':outcomes,'metrics':metrics,'training_authorized':False}


def check(report,*,pipeline_sha256,expected_sha256,pcm_sha256,group_sha256):
    """Check pinned local qualification, never authorize training or a voice."""
    for value in (pipeline_sha256,expected_sha256,pcm_sha256,group_sha256):
        sha(value)
    if (not isinstance(report,dict) or report.get('schema')!=SCHEMA or report.get('protocol')!=PROTOCOL
            or report.get('limits')!=LIMITS or report.get('pipeline_sha256')!=pipeline_sha256
            or report.get('training_authorized') is not False or digest(report)!=expected_sha256):
        raise PermissionError('Qualification identity or policy mismatch')
    sha(report['independence_evidence_sha256'])
    metrics=evaluate(report['outcomes'],pipeline_sha256)
    if metrics!=report.get('metrics') or not metrics['passes']:
        raise PermissionError('Synthesis candidate qualification failed')
    if any(row['pcm_sha256']==pcm_sha256 or row['group_sha256']==group_sha256 for row in report['outcomes']):
        raise PermissionError('Collection overlaps held-out audio or source group')
    return expected_sha256


def propose_qualified(block, observation, review, *, pipeline_sha256, qualification_report,
                      qualification_sha256, group_sha256):
    """Only the pinned, passing review-assisted extraction policy may proceed."""
    check(qualification_report,pipeline_sha256=pipeline_sha256,expected_sha256=qualification_sha256,
          pcm_sha256=source(block)['pcm_sha256'],group_sha256=group_sha256)
    result=propose_reviewed(block,observation,review,pipeline_sha256=pipeline_sha256)
    return {**result,'qualification_sha256':qualification_sha256,'group_sha256':group_sha256}


def qualify_cases(cases, *, pipeline_sha256, independence_evidence, progress=None):
    """Evaluate actual selection on a bounded iterable of private held-out cases.

    Each item is (block, observation, independent reviewed evidence, reference).
    The operator must freeze the policy and the reference before seeing results;
    the two review stages must be independent. Retain source inputs privately.
    """
    sha(pipeline_sha256)
    attested(independence_evidence)
    outcomes=[]
    for index,(block,observation,review,reference) in enumerate(cases,1):
        if index>MAX_CASES:
            raise ValueError('Too many qualification cases')
        if progress is not None:
            progress(f'Evaluating synthesis candidate case {index}')
        proposal=propose_reviewed(block,observation,review,pipeline_sha256=pipeline_sha256)
        outcomes.append(case_outcome(block,proposal,reference))
    return qualification(outcomes,pipeline_sha256=pipeline_sha256,independence_evidence=independence_evidence)
