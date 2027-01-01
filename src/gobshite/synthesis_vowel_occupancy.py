"""Provisional CTC vowel-token occupancy, not vowel boundaries or stress.

Use only explicitly compared paths agreeing with the greedy hypothesis.
Do not extend blank cells or split multi-character IPA tokens.
"""
from collections import Counter
import math
from statistics import median

SCHEMA='gobshite.vowel-occupancy.v1'
# Exact pilot inventory, not a universal IPA tokenizer.
VOWELS=frozenset('i iː ɪ e ɛ æ a ɑ ɑː ɒ ɔ ɔː ʊ u uː ʌ ɜ ɜː ə eɪ aɪ ɔɪ əʊ oʊ aʊ ɪə eə ʊə'.split())
CONSONANTS=frozenset('p b t d k ɡ g f v θ ð s z ʃ ʒ h m n ŋ l ɫ r ɹ j w tʃ dʒ t͡ʃ d͡ʒ ʔ'.split())
FIELDS=('vowel-occupancy-ms','vowel-occupancy-share')
LEVELS=frozenset(('low','medium','high'))


def observed_words(obs, *, cluster, ivie_native=False):
    """Internal scoped path evidence; never include these rows in reports."""
    rate,start,end=(obs[k] for k in ('rate','start','end'))
    minimum_rate=16000 if ivie_native is True else 24000
    if (type(rate) is not int or not minimum_rate<=rate<=96000
            or type(start) is not int or type(end) is not int
            or not 0<=start<end or not 3*rate<=end-start<=25*rate):
        return None
    asr=obs.get('asr') or {}
    words=asr.get('words')
    diar=(obs.get('diarization') or {}).get('intervals')
    phones=obs.get('phones') or {}
    rows=phones.get('words')
    if (asr.get('flags')!=[] or not isinstance(words,list) or not 3<=len(words)<=300
            or not isinstance(diar,list) or not 1<=len(diar)<=8000
            or phones.get('schema')!='gobshite.synthesis-phones.v1'
            or not isinstance(rows,list) or not 1<=len(rows)<=300):
        return None
    safe={}
    cursor=start
    for w in words:
        a,b=w.get('start'),w.get('end')
        conf=w.get('confidence')
        if type(a) is not int or type(b) is not int or not cursor<=a<b<=end:
            return None
        cursor=b
        if (w.get('inside_core') is True and w.get('touches_block_edge') is False
                and type(conf) in (int,float) and math.isfinite(conf) and .8<=conf<=1
                ):
            speaker=cluster(diar,a,b)
            if speaker is not None:
                safe[a,b]=speaker
    measured=[]
    cursor=start
    for row in rows:
        a,b=row.get('start'),row.get('end')
        if type(a) is not int or type(b) is not int or not cursor<=a<b<=end:
            return None
        cursor=b
        if (a,b) not in safe or row.get('status')!='compared':
            continue
        seq=row.get('greedy_phones')
        variants=row.get('variants')
        if (not isinstance(seq,list) or not 1<=len(seq)<=64
                or any(not isinstance(p,str) or p not in VOWELS|CONSONANTS for p in seq)
                or row.get('best_hypothesis')!=seq
                or not isinstance(variants,list) or not 1<=len(variants)<=12):
            continue
        # One recognized vowel token; this does not establish syllable count.
        vowels=[i for i,p in enumerate(seq) if p in VOWELS]
        if len(vowels)!=1:
            continue
        compared=[v for v in variants if isinstance(v,dict) and v.get('status')=='compared']
        if len(compared)!=len(variants) or any(
                type(v.get('mean_path_log_probability')) not in (int,float)
                or not math.isfinite(v['mean_path_log_probability'])
                or v['mean_path_log_probability']>0 for v in compared):
            continue
        best=[v for v in compared if v.get('phones')==seq]
        if len(best)!=1 or any(v is not best[0] and
                v['mean_path_log_probability']>=best[0]['mean_path_log_probability'] for v in compared):
            continue
        intervals=best[0].get('intervals')
        if not isinstance(intervals,list) or len(intervals)!=len(seq):
            continue
        pos=a
        valid=True
        for p,interval in zip(seq,intervals):
            if not isinstance(interval,dict):
                valid=False
                break
            lo,hi=interval.get('start'),interval.get('end')
            if (interval.get('phone')!=p or type(lo) is not int or type(hi) is not int
                    or not pos<=lo<hi<=b):
                valid=False
                break
            pos=hi
        if not valid:
            continue
        interval=intervals[vowels[0]]
        measured.append({'start':interval['start'],'end':interval['end'],
                         'word_start':a,'word_end':b,'token':seq[vowels[0]],
                         'cluster':safe[a,b]})
    return measured


def describe(obs, *, cluster):
    measured=observed_words(obs,cluster=cluster)
    if measured is None or len(measured)<3:
        return None
    rate=obs['rate']
    durations=[(r['end']-r['start'])*1000/rate for r in measured]
    shares=[(r['end']-r['start'])/(r['word_end']-r['word_start']) for r in measured]
    return dict(schema=SCHEMA,evidence='greedy-agreeing-ctc-path-occupancy',
        words=len(durations),median_occupancy_ms=round(median(durations),4),
        median_word_share=round(median(shares),6))


def bins(d):
    if (not isinstance(d,dict) or d.get('schema')!=SCHEMA
            or d.get('evidence')!='greedy-agreeing-ctc-path-occupancy'):
        return {}
    n,ms,share=(d.get(k) for k in ('words','median_occupancy_ms','median_word_share'))
    if (type(n) is not int or not 3<=n<=300 or type(ms) not in (int,float)
            or not math.isfinite(ms) or not 0<ms<=25000 or type(share) not in (int,float)
            or not math.isfinite(share) or not 0<share<=1):
        return {}
    return {'vowel-occupancy-ms':'low' if ms<60 else 'medium' if ms<120 else 'high',
            'vowel-occupancy-share':'low' if share<.2 else 'medium' if share<.4 else 'high'}


def histogram(value,maximum):
    """Return the common measured-clip denominator, or None if invalid."""
    if (type(maximum) is not int or maximum<0 or not isinstance(value,dict)
            or set(value)!=set(FIELDS)):
        return None
    totals=set()
    for counts in value.values():
        if (not isinstance(counts,dict) or not set(counts)<=LEVELS
                or any(type(n) is not int or not 0<=n<=maximum for n in counts.values())):
            return None
        totals.add(sum(counts.values()))
    if len(totals)!=1:
        return None
    n=next(iter(totals))
    return n if n<=maximum else None


class Priorities:
    def __init__(self):
        self.selected=Counter()

    def evaluate(self,row):
        reasons=[]
        for field,value in sorted(bins(row.get('vowel_occupancy')).items()):
            n=self.selected[row['region'],field,value]
            reasons.append(dict(field=field,bin=value,already_selected=n,
                evidence='greedy-agreeing-ctc-path-occupancy'))
        return sum(1/(1+r['already_selected']) for r in reasons)/len(FIELDS),reasons

    def select(self,row):
        for field,value in bins(row.get('vowel_occupancy')).items():
            self.selected[row['region'],field,value]+=1
