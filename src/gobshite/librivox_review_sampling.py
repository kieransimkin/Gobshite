"""Deterministic, outcome-blind selection of bounded human feedback cohorts.

Reader catalogue labels are attribution leads, not confirmed regional accents.
Only exact, already metadata-validated reviewed chapter identities enter here.
"""
from collections import Counter

from . import licensed_speech_pending as cv
from . import licensed_speech_priority as coverage
from . import librivox_reader_priority as priority
from . import librivox_demonstration_acquisition as demo
from . import librivox_narrator_attribution as attribution
from . import librivox_expanded_readers as extra

SCHEMA='gobshite.librivox-review-selection.v1'
UNKNOWN='mixed-or-unknown'
MAX_COHORTS=1024
SCALE=1_000_000


def region(reader):
    if reader in priority.REGIONAL_LEADS:
        return priority.REGIONAL_LEADS[reader]
    if reader in extra.READERS:
        return extra.REGIONS.get(reader,UNKNOWN)
    return next((r[4] or UNKNOWN for r in attribution.EVIDENCE if r[0]==reader),UNKNOWN)


def select(chapters,*,budget,gaps=None):
    """Greedily cover distinct regions/readers, then weighted marginal chapters.

    Inputs are maps of source SHA-256 to reader ID in durable insertion order.
    Decisions are deliberately absent. Cohort granularity may prevent perfect
    balance; recency only breaks otherwise equal scores. Duplicate chapters
    spend no additional coverage credit.
    """
    if (not isinstance(chapters,list) or not 1<=len(chapters)<=MAX_COHORTS
            or type(budget) is not int or not 1<=budget<=len(chapters)):
        raise ValueError('Invalid feedback sample bounds')
    population={}
    for cohort in chapters:
        if not isinstance(cohort,dict) or not 1<=len(cohort)<=10:
            raise ValueError('Invalid cohort chapter population')
        for key,reader in cohort.items():
            if (not isinstance(key,str) or not cv.HEX.fullmatch(key)
                    or not demo.known_reader(reader)
                    or (key in population and population[key]!=reader)):
                raise ValueError('Conflicting sample chapter attribution')
            population[key]=reader
    regions=set(priority.REGIONAL_LEADS.values())|{r[4] for r in attribution.EVIDENCE if r[4]}
    regions.update(extra.REGIONS[r] for r in population.values() if r in extra.REGIONS)
    weights=coverage.weights(regions,{} if gaps is None else gaps)
    weights[UNKNOWN]=1
    selected={}
    by_reader=Counter()
    by_region=Counter()
    remaining=set(range(len(chapters)))
    indices=[]
    def gain(counts,prior,weight):
        return sum(weight.get(key,1)*SCALE//(1+prior[key]+offset)
                   for key,n in counts.items() for offset in range(n))
    while len(indices)<budget:
        def score(i):
            readers=Counter(reader for key,reader in chapters[i].items() if key not in selected)
            regions=Counter()
            for reader,n in readers.items():
                regions[region(reader)]+=n
            return (sum(not by_region[r] for r in regions),
                    sum(not by_reader[r] for r in readers),
                    gain(regions,by_region,weights),gain(readers,by_reader,{}),
                    sum(readers.values()),i)
        best=max(remaining,key=score)
        remaining.remove(best)
        indices.append(best)
        for key,reader in chapters[best].items():
            if key not in selected:
                selected[key]=reader
                by_reader[reader]+=1
                by_region[region(reader)]+=1
    # Retain original manifest ordering, not the greedy traversal order.
    indices.sort()
    def counts(values):
        reader_counts=Counter(values)
        regional_counts=Counter()
        for reader,n in reader_counts.items():
            regional_counts[region(reader)]+=n
        return dict(sorted(reader_counts.items())),dict(sorted(regional_counts.items()))
    population_readers,population_regions=counts(population.values())
    report={'schema':SCHEMA,'policy':'distinct-leads-then-weighted-marginal-chapters-v1',
            'population_cohorts':len(chapters),'selected_cohorts':len(indices),
            'selected_indices':indices,'population_reader_counts':population_readers,
            'population_region_counts':population_regions,
            'selected_reader_counts':dict(sorted(by_reader.items())),
            'selected_region_counts':dict(sorted(by_region.items())),
            'regional_weights':weights,'training_authorized':False}
    return indices,report
