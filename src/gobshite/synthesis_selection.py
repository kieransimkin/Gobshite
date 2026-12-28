"""Pure, source-clock-preserving candidate selection for synthesis review.

This module deliberately consumes qualified detector/aligner evidence. It is
not a diarizer, permission verifier, live receiver or training importer.
Coordinates are integer frames on the original decoded PCM timeline.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Word:
    start: int
    end: int
    text: str
    confidence: float
    phones: tuple[str, ...] = ()  # Observed/aligned phones; empty means unknown.
    clause_end: bool = False  # Acoustic/linguistic boundary evidence, not just ASR punctuation.


@dataclass(frozen=True)
class Turn:
    start: int
    end: int
    speaker: str  # Anonymous session-local cluster, not an inferred identity.
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Quality:
    start: int
    end: int
    speech_quality: float  # Calibrated [0,1] scores, not raw MOS values.
    clean_background: float
    overlap: float
    music: float
    clipped: float
    bandwidth_hz: int
    aligned: bool  # Independent alignment check, not ASR confidence alone.


@dataclass(frozen=True)
class Candidate:
    source: str  # Immutable source digest or manifest ID.
    start: int
    end: int
    speaker: str
    text: str
    phones: tuple[str, ...]
    quality: float
    rate: int

    @property
    def seconds(self):
        return (self.end-self.start)/self.rate


def _interval(start, end, total):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= total:
        raise ValueError('Invalid original-source frame interval')


def _prob(value):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('Expected calibrated finite probability/quality score')
    return value


def candidates(source, rate, total, turns, quality, *, min_seconds=3., max_seconds=20.):
    """Propose intact utterances; strict provisional gates, pending human review.

    Turn/quality providers must be versioned and independently qualified. A
    quality row is an exhaustive interval summary (including overlap/music),
    not a sparse point sample. Missing/unknown evidence blocks candidates.
    """
    if (not isinstance(source,str) or not source or type(rate) is not int
            or not 8000 <= rate <= 192000 or type(total) is not int or total <= 0
            or not 1 <= min_seconds <= max_seconds <= 30):
        raise ValueError('Invalid source clock or duration policy')
    if len(turns)>1000 or len(quality)>20000:
        raise ValueError('Process bounded source blocks')
    ordered = sorted(quality,key=lambda q:q.start)
    last=0
    for q in ordered:
        _interval(q.start,q.end,total)
        if q.start<last:
            raise ValueError('Overlapping quality intervals')
        last=q.end
        for v in (q.speech_quality,q.clean_background,q.overlap,q.music,q.clipped):
            _prob(v)
        if type(q.bandwidth_hz) is not int or not 0 <= q.bandwidth_hz <= rate//2 or type(q.aligned) is not bool:
            raise ValueError('Invalid bandwidth or alignment evidence')
    # Any overlapping diarized turns are a veto even if the quality detector
    # disagrees. A boundary may not cut across another speaker's turn.
    ordered_turns=sorted(turns,key=lambda t:t.start)
    result=[]
    for i,turn in enumerate(ordered_turns):
        _interval(turn.start,turn.end,total)
        if not isinstance(turn.speaker,str) or not turn.speaker or len(turn.words)>1000:
            raise ValueError('Invalid bounded diarized turn')
        last=turn.start
        for w in turn.words:
            _interval(w.start,w.end,total)
            if (w.start<last or w.end>turn.end or not isinstance(w.text,str) or not w.text.strip()
                    or type(w.clause_end) is not bool or not isinstance(w.phones,tuple)
                    or any(not isinstance(p,str) or not p for p in w.phones)):
                raise ValueError('Invalid ordered aligned word evidence')
            _prob(w.confidence)
            last=w.end
        if not turn.words:
            continue
        words=turn.words
        # Endpoints use actual word boundaries plus only available quiet margin.
        # The evidence adapter must exclude incomplete words at block edges.
        breaks=[0]
        for j in range(1,len(words)):
            gap=(words[j].start-words[j-1].end)/rate
            if gap>=.25 or (words[j-1].clause_end and gap>=.10):
                breaks.append(j)
        breaks.append(len(words))
        for a in breaks[:-1]:
            for b in breaks[1:]:
                if b<=a:
                    continue
                if (words[b-1].end-words[a].start)/rate>max_seconds:
                    break
                # Preserve natural quiet padding but never borrow a neighbour word.
                left=turn.start if a==0 else words[a-1].end
                right=turn.end if b==len(words) else words[b].start
                start=max(left,words[a].start-round(.10*rate))
                end=min(right,words[b-1].end+round(.15*rate))
                duration=(end-start)/rate
                if not min_seconds<=duration<=max_seconds:
                    continue
                if any(t.start<end and start<t.end for k,t in enumerate(ordered_turns) if k!=i):
                    continue
                segment=words[a:b]
                if min(w.confidence for w in segment)<.65 or sum(w.confidence for w in segment)/len(segment)<.90:
                    continue
                covered=0; weighted=0.; cursor=start
                for q in ordered:
                    lo,hi=max(start,q.start),min(end,q.end)
                    if hi<=lo:
                        continue
                    if (lo!=cursor or not q.aligned or q.speech_quality<.65 or q.clean_background<.70
                            or q.overlap>.05 or q.music>.05 or q.clipped>.001 or q.bandwidth_hz<8000):
                        break
                    covered+=hi-lo; cursor=hi
                    weighted+=(hi-lo)*(.55*q.speech_quality+.45*q.clean_background)
                if covered!=end-start:
                    continue
                # Unknown phone spans are not bridged into invented diphones.
                phones=tuple(p for w in segment for p in (w.phones or ('',)))
                result.append(Candidate(source,start,end,turn.speaker,' '.join(w.text for w in segment),
                                        phones,weighted/covered,rate))
                if len(result)>10000:
                    raise ValueError('Candidate limit exceeded; reduce block size')
    return result


def features(clip):
    """Unique observed mono-, di-, triphones; never bridge unknown spans."""
    return {tuple(clip.phones[i:i+n]) for n in (1,2,3) for i in range(len(clip.phones)-n+1)
            if all(clip.phones[i:i+n])}


def select(pool, *, max_seconds, coverage=None, speaker_seconds=None, speaker_cap=600.):
    """Greedy diminishing-return coverage under duration and speaker budgets.

    For production, keep coverage and speaker counters per *reviewed dialect*
    and stable consented speaker, not merely anonymous per-session clusters.
    No candidate is approved by this ranking operation.
    """
    if not math.isfinite(max_seconds) or max_seconds<=0 or not math.isfinite(speaker_cap) or speaker_cap<=0:
        raise ValueError('Invalid selection budget')
    if len(pool)>10000:
        raise ValueError('Bound the selection pool')
    covered=Counter(coverage or {}); seconds=Counter(speaker_seconds or {})
    remaining=list(pool); chosen=[]; used=0.
    while remaining:
        best=None; best_key=None
        for c in remaining:
            if (used+c.seconds>max_seconds or seconds[c.speaker]+c.seconds>speaker_cap
                    or any(x.source==c.source and x.start<c.end and c.start<x.end for x in chosen)):
                continue
            novelty=sum(1/(1+covered[f]) for f in features(c))/max(1,len(features(c)))
            duration_fit=max(0.,1-abs(c.seconds-7)/13)
            balance=1/(1+seconds[c.speaker]/max(1,speaker_cap/4))
            score=.55*c.quality+.25*novelty+.10*duration_fit+.10*balance
            key=(-score,c.source,c.start,c.end,c.speaker)
            if best_key is None or key<best_key:
                best,best_key=c,key
        if best is None:
            break
        remaining.remove(best); chosen.append(best); used+=best.seconds
        seconds[best.speaker]+=best.seconds
        covered.update(features(best))
    return chosen
