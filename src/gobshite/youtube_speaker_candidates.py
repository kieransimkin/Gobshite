"""Propose native speaker clips from block-local reviewed-origin leads.

No acoustic qualification, speaker identity, consent, or training admission.
Only the private analysis bridge constructs the input chains and reports.
"""
import hashlib
import math

from . import street_interviews as street
from . import youtube_audio as audio
from .synthesis_linguistic_coverage import cluster

SCHEMA='gobshite.youtube-speaker-candidates.v1'
PRIORITY={street.ORIGIN:0,street.UPBRINGING:0,street.BIRTH:1,street.RESIDENCE:2}


def native_range(block,obs,turn):
    """Recover exact word-frame boundaries, never slice from rounded ms."""
    words=obs['asr']['words']
    rate=block.rate
    starts=[i for i,w in enumerate(words) if w['start']*1000//rate==turn['start_ms']]
    ends=[i for i,w in enumerate(words) if w['end']*1000//rate==turn['end_ms']]
    if len(starts)!=1 or len(ends)!=1 or starts[0]>ends[0]:
        return None
    selected=words[starts[0]:ends[0]+1]
    a,b=selected[0]['start'],selected[-1]['end']
    if (not block.core_start<=a<b<=block.core_end
            or not 3*rate<=b-a<=20*rate
            or ' '.join(w['text'].strip() for w in selected)!=turn['text']):
        return None
    for w in selected:
        confidence=w.get('confidence')
        if (w.get('inside_core') is not True or w.get('touches_block_edge') is not False
                or type(confidence) not in (int,float) or not math.isfinite(confidence)
                or not .8<=confidence<=1):
            return None
    # Word-level single-speaker evidence alone is insufficient: another
    # speaker could be active between otherwise safe words.
    if cluster(obs['diarization']['intervals'],a,b) is None:
        return None
    return a,b


def propose(block,obs,entries,*,receipt_pin):
    """Rank whole safe turns; attach only same-chain, same-cluster evidence."""
    if obs['asr'].get('flags')!=[]:
        return {'schema':SCHEMA,'rows':[],'training_authorized':False}
    result=[]
    for entry in entries:
        inventory=entry['inventory']
        report=entry['report']
        if (inventory['receipt_sha256']!=receipt_pin
                or report['receipt_sha256']!=receipt_pin
                or report['turns_sha256']!=audio.digest(inventory)
                or report['accent_verified'] is not False
                or report['training_authorized'] is not False):
            raise ValueError('Candidate origin evidence differs from bound turns')
        claims=report['speaker_origin_leads']
        for turn in inventory['turns']:
            supporting=[c for c in claims if c['cluster']==turn['cluster']]
            if not supporting:
                continue
            bounds=native_range(block,obs,turn)
            if bounds is None:
                continue
            a,b=bounds
            # Stronger linguistic context comes from origin/upbringing,
            # not simply where the person is currently living.
            best=min(PRIORITY[c['claim_kind']] for c in supporting)
            strongest={c['place'] for c in supporting if PRIORITY[c['claim_kind']]==best}
            ambiguous=len(strongest)>1
            contains_claim=any(c['utterance_ms']==[turn['start_ms'],turn['end_ms']]
                               for c in supporting)
            raw=block.slice(a,b)
            row={'cluster':turn['cluster'],'native_frames':[a,b],
                 'pcm_sha256':hashlib.sha256(raw).hexdigest(),
                 'source_block_pcm_sha256':block.pcm_sha256,
                 'rate':block.rate,'channels':block.channels,
                 'turns_sha256':report['turns_sha256'],
                 'origin_report_sha256':audio.digest(report),
                 'origin_claims':supporting,
                 'contains_origin_claim':contains_claim,
                 'multiple_strongest_places':ambiguous,
                 'evidence_priority':best,
                 'acoustic_qualified':False,'review_required':True,
                 'training_authorized':False}
            # Prefer unambiguous, stronger origin evidence and ordinary
            # speech rather than the utterance giving the location itself.
            key=(ambiguous,best,contains_claim,-(b-a),a,turn['cluster'])
            result.append((key,row))
    return {'schema':SCHEMA,'rows':[row for _,row in sorted(result,key=lambda x:x[0])],
            'training_authorized':False}
