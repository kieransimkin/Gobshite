"""Compact statistics from independently reviewed staged evidence, not model predictions."""
from collections import Counter
import math
import unicodedata

SCHEMA = 'gobshite.reviewed-speech-metrics.v1'
MAX_SYMBOLS = 256
MAX_TOKENS = 16000
# Half-open bins except the final upper endpoint, which is inclusive.
BINS = {
    'speech_quality': (0.7, 0.8, 0.9),
    'clean_background': (0.7, 0.8, 0.9),
    'overlap': (0.01, 0.025, 0.05),
    'music': (0.01, 0.025, 0.05),
    'clipped': (0.0001, 0.0005, 0.001),
    'bandwidth_hz': (8000, 12000, 16000),
}


def symbol(value):
    return (isinstance(value,str) and 0<len(value)<=64 and
            not any(c.isspace() or unicodedata.category(c).startswith('C') for c in value))


def integer(value, low, high):
    return type(value) is int and low<=value<=high


def phones(record,review):
    if review['transcript'] != record['candidate']['text']:
        return 'transcript-changed',None
    words=record.get('reviewed_candidate_evidence',{}).get('words')
    if not isinstance(words,list) or not 1<=len(words)<=1000:
        return 'unavailable',None
    a,b=record['candidate']['start'],record['candidate']['end']
    cursor=a
    known=0
    counts=Counter()
    texts=[]
    for w in sorted(words,key=lambda w:w['start']):
        if not integer(w['start'],cursor,b-1) or not integer(w['end'],w['start']+1,b):
            return 'unavailable',None
        cursor=w['end']
        seq=w['phones']
        if not isinstance(seq,list) or len(seq)>MAX_TOKENS or not all(symbol(p) for p in seq):
            return 'unavailable',None
        texts.append(w['text'])
        known+=bool(seq)
        counts.update(seq)
        if len(counts)>MAX_SYMBOLS or counts.total()>MAX_TOKENS:
            return 'unavailable',None
    if ' '.join(texts)!=record['candidate']['text']:
        return 'unavailable',None
    return 'reviewed-sequences',dict(words=len(words),words_with_phones=known,tokens=dict(sorted(counts.items())))


def quality(record):
    rows=record.get('reviewed_candidate_evidence',{}).get('quality_intervals')
    if not isinstance(rows,list) or not 1<=len(rows)<=20000:
        return None
    a,b=record['candidate']['start'],record['candidate']['end']
    rate=record['source']['rate']
    cursor=a
    bins={k:[0]*4 for k in BINS}
    for row in sorted(rows,key=lambda r:r['start']):
        lo,hi=max(a,row['start']),min(b,row['end'])
        if not integer(lo,cursor,b-1) or lo!=cursor or not integer(hi,lo+1,b) or row['aligned'] is not True:
            return None
        for key,edges in BINS.items():
            v=row[key]
            if key=='bandwidth_hz':
                if not integer(v,0,rate//2):
                    return None
            elif type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1:
                return None
            bins[key][sum(v>=edge for edge in edges)]+=hi-lo
        cursor=hi
    if cursor!=b:
        return None
    return dict(rate=rate,frames=b-a,bins=bins)


def summarize(entry):
    record,review=entry['record'],entry['review']
    state,sequence=phones(record,review)
    return dict(schema=SCHEMA,phone_state=state,phones=sequence,quality=quality(record))


class Metrics:
    def __init__(self):
        self.clips=0
        self.states=Counter()
        self.words=self.known=self.tokens=0
        self.occurrences=Counter()
        self.clip_hits=Counter()
        self.quality_clips=0
        self.quality_seconds=0.
        self.bins={k:[0.]*4 for k in BINS}

    def add(self,item,seconds):
        self.clips+=1
        if item is None:
            self.states['not-indexed']+=1
            return
        if (not isinstance(item,dict) or set(item)!={'schema','phone_state','phones','quality'}
                or item['schema']!=SCHEMA or item['phone_state'] not in
                ('reviewed-sequences','transcript-changed','unavailable')):
            raise ValueError('Invalid cached speech metrics')
        state=item['phone_state']
        self.states[state]+=1
        p=item['phones']
        if state=='reviewed-sequences':
            if (not isinstance(p,dict) or set(p)!={'words','words_with_phones','tokens'}
                    or not integer(p['words'],1,1000) or not integer(p['words_with_phones'],0,p['words'])
                    or not isinstance(p['tokens'],dict) or len(p['tokens'])>MAX_SYMBOLS
                    or any(not symbol(k) or not integer(v,1,MAX_TOKENS) for k,v in p['tokens'].items())):
                raise ValueError('Invalid cached phone counts')
            n=sum(p['tokens'].values())
            if not p['words_with_phones']<=n<=MAX_TOKENS or bool(n)!=bool(p['words_with_phones']):
                raise ValueError('Invalid cached phone coverage')
            self.words+=p['words']
            self.known+=p['words_with_phones']
            self.tokens+=n
            self.occurrences.update(p['tokens'])
            self.clip_hits.update(p['tokens'].keys())
        elif p is not None:
            raise ValueError('Unexpected phone counts')
        q=item['quality']
        if q is not None:
            if (not isinstance(q,dict) or set(q)!={'rate','frames','bins'}
                    or not integer(q['rate'],8000,192000) or not integer(q['frames'],1,60*q['rate'])
                    or abs(q['frames']/q['rate']-seconds)>1e-8
                    or not isinstance(q['bins'],dict) or set(q['bins'])!=set(BINS)):
                raise ValueError('Invalid cached quality clock')
            for key,counts in q['bins'].items():
                if (not isinstance(counts,list) or len(counts)!=4
                        or not all(integer(v,0,q['frames']) for v in counts) or sum(counts)!=q['frames']):
                    raise ValueError('Invalid cached quality histogram')
                for i,n in enumerate(counts):
                    self.bins[key][i]+=n/q['rate']
            self.quality_clips+=1
            self.quality_seconds+=q['frames']/q['rate']

    def report(self):
        top=sorted(self.occurrences,key=lambda k:(-self.occurrences[k],k))[:128]
        return dict(schema=SCHEMA,clips=self.clips,
            phone_states={k:self.states[k] for k in ('not-indexed','reviewed-sequences','transcript-changed','unavailable')},
            words=self.words,words_with_phones=self.known,phone_tokens=self.tokens,
            distinct_symbols=len(self.occurrences),
            symbols=[dict(symbol=k,tokens=self.occurrences[k],clips=self.clip_hits[k]) for k in top],
            omitted_symbols=len(self.occurrences)-len(top),
            omitted_tokens=self.tokens-sum(self.occurrences[k] for k in top),
            quality_clips=self.quality_clips,quality_seconds=self.quality_seconds,
            quality_histograms={k:dict(edges=list(BINS[k]),seconds=v) for k,v in self.bins.items()},
            phone_boundaries_verified=False,training_authorized=False)
