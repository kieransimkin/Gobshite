"""Bounded alias diversity per existing linguistic target.

An alias is an attributed review label, not a verified independent person.
Acoustic matches remain provisional; do not infer a speaker's accent from them.
"""
import re
import math
from collections import Counter

SCHEMA='gobshite.target-alias-coverage.v1'
MAX_ALIASES=3
MAX_WEIGHT=.5
PIN=re.compile(r'[0-9a-f]{64}')
IDENT=re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


class Coverage:
    def __init__(self,targets):
        self.targets=targets
        self.aliases={r:{ident:set() for ident in entries}
                      for r,entries in targets.items()}

    def add(self,item):
        region=item['region']
        alias=item['diversity']['speaker']
        if not isinstance(alias,str) or not PIN.fullmatch(alias):
            raise ValueError('Invalid reviewed alias digest')
        entries=self.targets[region]
        for key,phrase in (('reviewed',True),('provisional',False)):
            hits=item[key]
            if not isinstance(hits,list) or len(hits)>len(entries):
                raise ValueError('Invalid indexed target hits')
            for ident in hits:
                target=entries[ident]
                if (target['kind']=='phrase')!=phrase:
                    raise ValueError('Target evidence kind differs')
                seen=self.aliases[region][ident]
                if len(seen)<min(MAX_ALIASES,target['min_clips']):
                    seen.add(alias)

    def report(self,targets_sha256):
        return dict(schema=SCHEMA,targets_sha256=targets_sha256,
            regions={r:{ident:dict(alias_target=min(MAX_ALIASES,target['min_clips']),
                    observed_aliases_capped=len(self.aliases[r][ident]))
                for ident,target in entries.items()} for r,entries in self.targets.items()},
            training_authorized=False)


def target_gaps(report,regions,targets_sha256):
    """Validate against the same approved clip counts, then return mean gaps.

    A capped count of zero is a measured absence of target hits, not proof that
    an accent or pronunciation is absent from the wider population.
    """
    if (not isinstance(report,dict) or report.get('schema')!=SCHEMA
            or report.get('training_authorized') is not False
            or not isinstance(targets_sha256,str) or not PIN.fullmatch(targets_sha256)
            or report.get('targets_sha256')!=targets_sha256
            or not isinstance(regions,dict) or not 1<=len(regions)<=32
            or not isinstance(report.get('regions'),dict)
            or set(report['regions'])!=set(regions)):
        raise ValueError('Invalid target alias coverage binding')
    result={}
    total=0
    for region,rows in report['regions'].items():
        approved=regions[region]
        counts=approved['targets']
        if (not isinstance(region,str) or not IDENT.fullmatch(region)
                or not isinstance(rows,dict) or not isinstance(counts,dict)
                or set(rows)!=set(counts) or not 1<=len(rows)<=32):
            raise ValueError('Invalid target alias inventory')
        total+=len(rows)
        if total>128:
            raise ValueError('Too many target alias entries')
        clips=approved['approved_clips']
        if type(clips) is not int or not 0<=clips<=10**9:
            raise ValueError('Invalid approved clip count')
        missing={}
        for ident,row in rows.items():
            target=counts[ident]
            if (not isinstance(ident,str) or not IDENT.fullmatch(ident)
                    or not isinstance(row,dict)
                    or set(row)!={'alias_target','observed_aliases_capped'}):
                raise ValueError('Invalid target alias count')
            quota=target['target_clips']
            basis=target['count_basis']
            if type(quota) is not int or not 1<=quota<=100:
                raise ValueError('Invalid target quota')
            if basis=='reviewed-transcript':
                field='reviewed_phrase_clips'
            elif basis=='provisional-acoustic':
                field='provisional_acoustic_clips'
            else:
                raise ValueError('Unknown target evidence basis')
            matched=target[field]
            cap=row['alias_target']
            observed=row['observed_aliases_capped']
            if (type(matched) is not int or not 0<=matched<=clips
                    or type(cap) is not int or cap!=min(MAX_ALIASES,quota)
                    or type(observed) is not int or not 0<=observed<=min(matched,cap)
                    or bool(observed)!=bool(matched)):
                raise ValueError('Alias count contradicts approved target evidence')
            missing[ident]=1-observed/cap
        result[region]=missing
    return result


def gaps(report,regions,targets_sha256):
    return {region:sum(values.values())/len(values)
            for region,values in target_gaps(report,regions,targets_sha256).items()}


def feedback_gaps(report, targets, targets_sha256):
    """Optional feedback is advisory and must match the requested inventory."""
    if not isinstance(report,dict) or report.get('training_authorized') is not False:
        return None
    try:
        values=target_gaps(report['target_alias_coverage'],report['regions'],targets_sha256)
        if set(values)!=set(targets) or any(set(v)!=set(targets[r]) for r,v in values.items()):
            return None
        for region,entries in targets.items():
            for ident,target in entries.items():
                row=report['regions'][region]['targets'][ident]
                if (row['target_clips']!=target['min_clips']
                        or (row['count_basis']=='reviewed-transcript')!=(target['kind']=='phrase')):
                    return None
        return values
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
        return None


def combine(duration,alias_gaps):
    """Keep duration demand intact; add bounded diversity demand for known regions."""
    if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1
           for v in alias_gaps.values()):
        raise ValueError('Invalid alias gap')
    return {r:max(g,MAX_WEIGHT*alias_gaps.get(r,0.)) for r,g in duration.items()}


class ReviewLeads:
    """Provisional review opportunities, not claims of additional aliases."""

    def __init__(self,alias_gaps):
        self.gaps=alias_gaps or {}
        self.selected=Counter()

    def evaluate(self,row):
        region=row['region']
        source=row['collection_permission_sha256']
        gaps=self.gaps.get(region,{})
        reasons=[]
        for ident in sorted(set(row['target_hits'])):
            gap=gaps.get(ident,0.)
            if gap>0:
                n=self.selected[region,source,ident]
                reasons.append(dict(target=ident,relative_shortfall=gap,
                    previously_selected_from_grant=n,
                    evidence='provisional-target-hit'))
        score=sum(r['relative_shortfall']/(1+r['previously_selected_from_grant'])
                  for r in reasons)
        return score,reasons

    def select(self,row):
        for ident in set(row['target_hits']):
            self.selected[row['region'],row['collection_permission_sha256'],ident]+=1
