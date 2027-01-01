"""Word-bound pronunciation review leads, distinct from acoustic target hits."""
from collections import Counter, defaultdict

KINDS=('word-phones','word-phones-exact')
MISSING='missing-phone-sequence'
UNMATCHED='unmatched-phone-sequence'
WEIGHTS={MISSING:1.,UNMATCHED:.5}


def word_evidence(entries,safe_words,phone_rows):
    """Return matching IDs and unresolved word opportunities.

    A word with a matching configured variant is not evidence for its opposite.
    Other safe occurrences of the same word may still be unresolved.
    The output carries target IDs and evidence categories only, no transcript.
    """
    groups=defaultdict(list)
    for ident,target in entries.items():
        if target['kind'] in KINDS:
            word,*needle=target['tokens']
            groups[word.replace('’',"'")].append((ident,target['kind'],needle))
    sequences=defaultdict(list)
    for row in phone_rows:
        span=(row['start'],row['end'])
        seq=row.get('greedy_phones')
        if span in safe_words and isinstance(seq,list) and 0<len(seq)<=1500:
            sequences[span].append(seq)
    hits=set()
    leads={}
    for span,word in safe_words.items():
        probes=groups.get(word)
        if not probes:
            continue
        observed=sequences[span]
        matched=set()
        for ident,kind,needle in probes:
            n=len(needle)
            if any(seq==needle if kind=='word-phones-exact' else
                   any(seq[i:i+n]==needle for i in range(len(seq)-n+1))
                   for seq in observed):
                matched.add(ident)
        if matched:
            hits.update(matched)
            continue
        state=UNMATCHED if observed else MISSING
        for ident,_,_ in probes:
            if ident not in leads or WEIGHTS[state]>WEIGHTS[leads[ident]]:
                leads[ident]=state
    return hits,{k:leads[k] for k in sorted(leads) if k not in hits}


def source_bonus(stats,unmet,score):
    """Small positive exploratory increment; never count leads as hits."""
    counts=stats.get('phonetic_opportunities')
    scanned=stats.get('scanned_clips',0)
    if not isinstance(counts,dict) or type(scanned) is not int or scanned<=0 or not unmet:
        return 0.
    values=[counts.get(k,0) for k in unmet]
    if any(type(n) is not int or not 0<=n<=scanned for n in values):
        return 0.
    return .1*(1-score)*sum(values)/(len(values)*scanned)


class ReviewLeads:
    """Diminishing credit for unresolved words; no change to coverage counts."""
    def __init__(self):
        self.selected=Counter()

    def evaluate(self,row,entries,remaining,alias_gaps):
        region=row['region']
        leads=row.get('phonetic_opportunities',{})
        reasons=[]
        if not isinstance(leads,dict):
            return 0.,[]
        for ident,state in sorted(leads.items()):
            target=entries.get(ident,{})
            if (target.get('kind') not in KINDS or state not in WEIGHTS
                    or ident in row['target_hits']):
                continue
            quota=target['min_clips']
            gap=max(max(0.,1-remaining.get(ident,0)/quota),alias_gaps.get(ident,0.))
            if gap:
                prior=self.selected[region,ident]
                reasons.append(dict(target=ident,evidence=state,
                    relative_shortfall=gap,previously_shortlisted=prior,
                    credit=WEIGHTS[state]*gap/(1+prior)))
        return sum(r['credit'] for r in reasons),reasons

    def select(self,row,reasons):
        for reason in reasons:
            self.selected[row['region'],reason['target']]+=1
