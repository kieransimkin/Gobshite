"""Deterministic pilot discovery targets from bundled editorial lexical evidence.

No external pack, network access, training, or claims of regional exclusivity.
The target manifest contains lexical evidence IDs, not recording contents.
"""
from collections import defaultdict
from importlib.resources import files
import json
import re

from . import synthesis_qualification as q
from . import synthesis_linguistic_coverage as lc
from .synthesis_shared import normalize_word

POLICY='bundled-regional-pilot-v3'
MAX_BYTES=2*1024**2
MAX_PHRASES=6
REGION=re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
TOKEN=re.compile(r"[a-z]+(?:'[a-z]+)*")
STATUS_RANK={'attested':0,'referenced':1,'illustrative':2}
PROBES=(
    ('pilot-rise','pitch-rise',()),
    ('pilot-fall','pitch-fall',()),
    ('pilot-phone-ai','phones',('a','ɪ')),
    ('pilot-phone-ou','phones',('ə','ʊ')),
)


FOOT_STRUT_REGIONS={'north-east','north-west','yorkshire','east-midlands','west-midlands'}
FOOT_STRUT=(('pilot-cut-foot',('cut','ʊ')),('pilot-cut-strut',('cut','ʌ')))


# Complete greedy-phone sequences, not forced transcriptions. The region
# sets select exploratory cohorts, not expected local pronunciations.
CONTRASTS=(
    ('bath-trap', 'accent-attention-2025', ('north-west','south-east'),
     (('pilot-bath-short',('bath','b','a','θ')),
      ('pilot-bath-long',('bath','b','ɑː','θ')))),
    ('face', 'accent-attention-2025', ('north-east','south-east'),
     (('pilot-day-mono',('day','d','eː')),
      ('pilot-day-di',('day','d','eɪ')))),
    ('goat', 'accent-attention-2025', ('north-east','south-east'),
     (('pilot-go-mono',('go','ɡ','oː')),
      ('pilot-go-di',('go','ɡ','əʊ')))),
    ('non-prevocalic-r', 'lancashire-rhoticity-2023', ('north-west','south-west'),
     (('pilot-hard-r',('hard','h','ɑː','ɹ','d')),
      ('pilot-hard-no-r-token',('hard','h','ɑː','d')))),
)


def bundled(name):
    path=files('gobshite.data').joinpath(name+'.json')
    with path.open('rb') as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError('Bundled linguistic inventory exceeds byte budget')
    return json.loads(raw)


def surface(expression):
    if not isinstance(expression,str) or not 1<=len(expression)<=256:
        return None
    words=tuple(normalize_word(w).replace('’',"'") for w in expression.split())
    if not 1<=len(words)<=8 or any(not TOKEN.fullmatch(w) for w in words):
        return None
    return words


def build(regions):
    """Generate at most 128 targets, no more than 18 per region.

    Reserve shared probes and existing cut pairs, then sourced lexical
    cues. Allocate additional contrasts as complete pairs, and use the
    remaining budget for illustrative lexical cues. Never use invented material.
    """
    regions=sorted(set(regions))
    if not 1<=len(regions)<=32 or any(not isinstance(r,str) or not REGION.fullmatch(r) for r in regions):
        raise ValueError('Invalid pilot region inventory')
    profiles,lexicon,sources=(bundled(k) for k in ('dialects','lexicon','sources'))
    mapped={k:v['region'].lower().replace(' ','-') for k,v in profiles.items()
            if v['kind']=='regional-target'}
    choices=defaultdict(dict)
    for item in lexicon:
        status=item['status']
        if status not in STATUS_RANK or 'contemporary' not in item['eras']:
            continue
        # A creative profile is never sufficient evidence by itself.
        # Retain leads explicitly associated with a regional profile even
        # when the same expression is also used in other regions/voices.
        scope={mapped[d] for d in item['dialects'] if d in mapped}
        if not scope.intersection(regions):
            continue
        words=surface(item['expression'])
        if words is None:
            continue
        refs=sorted(set(item['sources']))
        if any(key not in sources for key in refs) or (status!='illustrative' and not refs):
            raise ValueError('Unbound lexical evidence')
        # Stable order: evidence first, then lexical form. Multiple senses
        # with the same surface form need only one search target.
        priority=(STATUS_RANK[status],words,q.digest(item))
        value=(priority,{'status':status,'sources':refs,'entry_sha256':q.digest(item),
                         'associated_regions':sorted(scope)})
        for region in sorted(scope.intersection(regions)):
            old=choices[region].get(words)
            if old is None or priority<old[0]:
                choices[region][words]=value
    result={}
    evidence={}
    for region in regions:
        result[region]={ident:{'kind':kind,'tokens':list(tokens),'min_clips':2}
                        for ident,kind,tokens in PROBES}
        evidence[region]={ident:{'status':'shared-acoustic-probe','sources':[]}
                          for ident,_,_ in PROBES}
    left=128-4*len(regions)
    # Balanced pair only: never select just the hypothesised local variant.
    for region in regions:
        if region not in FOOT_STRUT_REGIONS or left<2:
            continue
        for ident,tokens in FOOT_STRUT:
            result[region][ident]={'kind':'word-phones','tokens':list(tokens),'min_clips':2}
            evidence[region][ident]={'status':'sourced-acoustic-probe','sources':['atlas-2022'],
                                     'basis':'foot-strut-contrast-pilot'}
        left-=2
    ranked={r:sorted(choices[r].items(),key=lambda pair:pair[1][0]) for r in regions}
    lexical_counts=defaultdict(int)

    def allocate_lexical(sourced, remaining):
        eligible={r:[row for row in ranked[r] if
                     (row[1][1]['status']!='illustrative')==sourced] for r in regions}
        for i in range(MAX_PHRASES):
            for region in regions:
                if not remaining:
                    return remaining
                if lexical_counts[region]>=MAX_PHRASES or i>=len(eligible[region]):
                    continue
                tokens,(_,basis)=eligible[region][i]
                ident='pilot-phrase-'+q.digest(list(tokens))[:20]
                if ident in result[region]:
                    raise ValueError('Lexical target identifier collision')
                result[region][ident]={'kind':'phrase','tokens':list(tokens),'min_clips':2}
                evidence[region][ident]=basis
                lexical_counts[region]+=1
                remaining-=1
        return remaining

    left=allocate_lexical(True,left)
    # Never trade source-backed lexical slots for new exploratory probes.
    # Family order is explicit and stable. Each region receives both
    # hypotheses or neither, with identical quotas.
    for family,source,cohorts,pair in CONTRASTS:
        if source not in sources:
            raise ValueError('Unbound pronunciation research source')
        for region in sorted(set(cohorts).intersection(regions)):
            if left<2:
                break
            for ident,tokens in pair:
                result[region][ident]={'kind':'word-phones-exact','tokens':list(tokens),'min_clips':2}
                evidence[region][ident]={'status':'sourced-acoustic-probe','sources':[source],
                                         'basis':family+'-contrast-pilot'}
            left-=2
    left=allocate_lexical(False,left)
    lc.targets(result,regions)
    return result,{'policy':POLICY,'targets_sha256':q.digest(result),
                   'lexicon_sha256':q.digest(lexicon),'profiles_sha256':q.digest(profiles),
                   'sources_sha256':q.digest(sources),'evidence':evidence,
                   'regional_exclusivity_verified':False,'training_authorized':False}


def summary(manifest):
    """Counts/digests only for the ordinary private coverage report."""
    return {k:v for k,v in manifest.items() if k!='evidence'}|{
        'evidence_counts':{r:{status:sum(v['status']==status for v in entries.values())
                            for status in (*STATUS_RANK,'shared-acoustic-probe','sourced-acoustic-probe')}
                           for r,entries in manifest['evidence'].items()}}
