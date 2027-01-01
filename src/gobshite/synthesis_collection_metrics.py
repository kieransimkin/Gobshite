"""Counts-only adaptive discovery planning; no dialect or training claims."""
from collections import defaultdict
import math


def policy(value, regions):
    if not isinstance(value, dict) or set(value) not in ({'target_pending_seconds', 'max_wait_seconds'},
                               {'target_pending_seconds', 'max_wait_seconds', 'linguistic_targets'}):
        raise ValueError('Invalid adaptive collection policy')
    targets = value['target_pending_seconds']
    if (not isinstance(targets, dict) or set(targets) != set(regions)
            or any(type(v) is not int or not 30 <= v <= 86400 for v in targets.values())
            or type(value['max_wait_seconds']) is not int
            or not 900 <= value['max_wait_seconds'] <= 86400):
        raise ValueError('Require bounded coverage targets for every configured region')
    if 'linguistic_targets' in value:
        from .synthesis_linguistic_coverage import targets as validate
        validate(value['linguistic_targets'], regions)
    return value


def defaults(regions):
    """Normal adaptive operation without an additional feature switch."""
    return {'target_pending_seconds':{r:300 for r in sorted(regions)},
            'max_wait_seconds':3600}


def queue_stats(db):
    """Read only scalar native-clock fields, counts and byte lengths, not PCM/text."""
    rows = db.execute('''SELECT json_extract(clips.body,'$.source.rate'),
        json_extract(clips.body,'$.source.channels'), json_extract(clips.body,'$.start'),
        json_extract(clips.body,'$.end'), length(clips.pcm),
        length(CAST(clips.body AS BLOB)), length(CAST(analyses.body AS BLOB))
        FROM clips LEFT JOIN analyses ON clips.id=analyses.clip_id LIMIT 5001''').fetchall()
    if len(rows) > 5000:
        raise ValueError('Discovery inventory exceeds bounded queue size')
    seconds = analysed_seconds = 0.
    analysed = used = 0
    for rate, channels, start, end, pcm, body, receipt in rows:
        if (any(type(v) is not int for v in (rate, channels, start, end, pcm, body))
                or not 24000 <= rate <= 96000 or channels not in (1, 2)
                or not 0 <= start < end or not 3*rate <= end-start <= 25*rate
                or pcm != (end-start)*channels*2 or body < 1
                or (receipt is not None and (type(receipt) is not int or receipt < 1))):
            raise ValueError('Invalid native discovery inventory')
        duration = (end-start)/rate
        seconds += duration
        used += pcm+body+(receipt or 0)
        if receipt is not None:
            analysed += 1
            analysed_seconds += duration
    return {'clips': len(rows), 'seconds': seconds, 'analysed_clips': analysed,
            'analysed_seconds': analysed_seconds, 'logical_bytes': used}


def recent_yield(counts):
    """Bounded speech and retention proxies, not calibrated clip quality."""
    if not isinstance(counts, dict):
        return None
    total, speech, retained = (counts.get(k) for k in
                              ('screened_seconds', 'speech_event_seconds', 'retained_clips'))
    if (type(total) not in (int, float) or type(speech) not in (int, float)
            or not math.isfinite(total) or not math.isfinite(speech)
            or not 0 < total <= 100000 or not 0 <= speech <= total
            or type(retained) is not int or not 0 <= 3*retained <= total+1e-6):
        return None
    return .4*(speech/total)+.6*min(1., 3*retained/total)


def linguistic_report(rows, settings):
    result = {}
    for region, targets in settings.get('linguistic_targets', {}).items():
        counts = {ident:0 for ident in targets}
        opportunities = defaultdict(int)
        prosodic = defaultdict(int)
        timing_bins=defaultdict(lambda:defaultdict(int))
        vowel_bins=defaultdict(lambda:defaultdict(int))
        from .synthesis_vowel_occupancy import histogram as vowel_histogram
        scanned = 0
        truncated = False
        for row in rows:
            if row['region'] != region:
                continue
            stats = row['stats'].get('linguistic', {})
            scanned += stats.get('scanned_clips', 0)
            truncated |= stats.get('truncated', False)
            timing=stats.get('word_timing_coverage',{})
            allowed={'aligned-word-rate':{'slow','medium','fast'},
                     'inter-word-gap-share':{'low','medium','high'},
                     'word-duration-variation':{'low','medium','high'}}
            if (isinstance(timing,dict) and set(timing)==set(allowed)
                    and all(isinstance(v,dict) and set(v)<=allowed[k]
                            and all(type(n) is int and 0<n<=stats.get('scanned_clips',0) for n in v.values())
                            for k,v in timing.items())):
                totals={sum(v.values()) for v in timing.values()}
                if len(totals)==1 and 0<next(iter(totals))<=stats.get('scanned_clips',0):
                    for field,values in timing.items():
                        for value,n in values.items():
                            timing_bins[field][value]+=n
            occupancy=stats.get('vowel_occupancy_coverage')
            if vowel_histogram(occupancy,stats.get('scanned_clips',0)):
                for field,values in occupancy.items():
                    for value,n in values.items():
                        vowel_bins[field][value]+=n
            for ident in counts:
                counts[ident] += stats.get('hits', {}).get(ident, 0)
                n=stats.get('phonetic_opportunities', {}).get(ident,0)
                if (targets[ident]['kind'] in ('word-phones','word-phones-exact')
                        and type(n) is int and 0<n<=stats.get('scanned_clips',0)):
                    opportunities[ident]+=n
                n=stats.get('prosodic_opportunities', {}).get(ident,0)
                if (targets[ident]['kind'] in ('pitch-rise','pitch-fall')
                        and type(n) is int and 0<n<=stats.get('scanned_clips',0)):
                    prosodic[ident]+=n
        result[region] = {'scanned_clips':scanned, 'truncated':truncated,
            'targets':{ident:{'matched_clips':count, 'target_clips':targets[ident]['min_clips'],
                              'shortfall_clips':max(0, targets[ident]['min_clips']-count)}
                       for ident,count in counts.items()}, 'hypotheses_only':True}
        if opportunities:
            result[region]['phonetic_opportunities']=dict(opportunities)
        if prosodic:
            result[region]['prosodic_opportunities']=dict(prosodic)
        if timing_bins:
            result[region]['word_timing_coverage']={k:dict(v) for k,v in sorted(timing_bins.items())}
        if vowel_bins:
            result[region]['vowel_occupancy_coverage']={k:dict(v) for k,v in sorted(vowel_bins.items())}
    return result


def rank(candidates, coverage, settings, now, *, approved_counts=None, alias_gaps=None, timing_baseline=None):
    """Candidates are already eligible; coverage includes non-due live sources."""
    latest = defaultdict(float)
    for row in coverage:
        latest[row['region']] = max(latest[row['region']], row['started'])
    totals = defaultdict(float)
    for row in coverage:
        totals[row['region']] += row['stats']['seconds']
    targets = settings['target_pending_seconds']
    linguistic = linguistic_report(coverage, settings)

    def key(row):
        started = row['started']
        # First sample all regions, then all sources. Overdue *eligible*
        # sources outrank any exploitation score, oldest first.
        if started == 0:
            return (0, latest[row['region']], row['region'], row['slot'])
        if now-started >= settings['max_wait_seconds']:
            return (1, started, 0., row['slot'])
        deficit = max(0., 1-totals[row['region']]/targets[row['region']])
        regional = linguistic.get(row['region'])
        unmet = []
        if regional and regional['scanned_clips']:
            gaps = regional['targets']
            unmet = [ident for ident,v in gaps.items() if v['shortfall_clips']]
            deficit = max(deficit, sum(v['shortfall_clips']/v['target_clips'] for v in gaps.values())/len(gaps))
        research_gap = 0.
        if approved_counts is not None and regional:
            # Approved material and pending hypotheses are distinct. Existing
            # pending hits reduce demand for yet more discovery, but never
            # count as accepted recordings.
            prior = approved_counts.get(row['region'], {})
            gaps = regional['targets']
            remaining = {ident:max(0, v['target_clips']-prior.get(ident,0))
                         for ident,v in gaps.items()}
            uncovered = {ident:max(0, n-gaps[ident]['matched_clips'])
                         for ident,n in remaining.items()}
            research_gap = sum(uncovered[k]/gaps[k]['target_clips'] for k in gaps)/len(gaps)
            unmet = [k for k,n in uncovered.items() if n]
            deficit = max(0., 1-totals[row['region']]/targets[row['region']])
            # Pending hypotheses cannot satisfy reviewed alias coverage.
            alias = (alias_gaps or {}).get(row['region'], {})
            if alias:
                research_gap = max(research_gap, .5*sum(alias.get(k,0.) for k in gaps)/len(gaps))
                unmet = [k for k in gaps if uncovered[k] or alias.get(k,0.)>0]
        if deficit == 0 and research_gap == 0:
            return (3, latest[row['region']], started, row['slot'])
        observed = row['yield']
        prediction = row.get('yield_prediction') or {}
        if prediction.get('estimated_yield') is not None:
            observed = prediction['estimated_yield']
        # Missing/zero-screen observations are unknown, not evidence of low yield.
        # Unknown observations get a neutral prior, and the overdue rule explores.
        score = .5 if observed is None else observed
        stats = row['stats'].get('linguistic', {})
        if unmet and stats.get('scanned_clips',0):
            hit_rate = sum(stats['hits'].get(ident,0) for ident in unmet)/(len(unmet)*stats['scanned_clips'])
            score = .5*score+.5*hit_rate
        from .synthesis_phonetic_leads import source_bonus
        score += source_bonus(stats,unmet,score)
        from .synthesis_timing_feedback import source_bonus as timing_bonus
        score += timing_bonus(stats,(timing_baseline or {}).get(row['region']),score)
        # Confirmed approved duration is positive evidence, not a rejection
        # rate. Missing review outcomes must not reduce a source score.
        outcome = row.get('approved_outcome') or {}
        confirmed = outcome.get('confirmed_fraction', 0.)
        score += .25*(1-score)*confirmed
        # Promote diversity within comparable eligible sources; no inference
        # of the speaker who will appear on a future broadcast.
        share = row.get('approved_source_share')
        if share is not None:
            score *= 1-.2*share
        return (2, -research_gap, -deficit, -score, started, row['slot'])
    return sorted(candidates, key=key)


def coverage_report(rows, settings):
    regions = {region: {'target_pending_seconds': target, 'pending_seconds': 0.,
                       'analysed_seconds': 0., 'pending_clips': 0, 'analysed_clips': 0,
                       'live_sources': 0, 'yield_observations': 0, 'mean_recent_yield': None,
                       'historical_yield_samples':0, 'forecast_sources':0,
                       'mean_predicted_yield':None, 'approved_outcome_sources':0,
                       'matched_approved_runs':0,'observed_approved_seconds':0.}
               for region, target in settings['target_pending_seconds'].items()}
    sums = defaultdict(float)
    predictions = defaultdict(float)
    for row in rows:
        out = regions[row['region']]
        s = row['stats']
        out['pending_seconds'] += s['seconds']
        out['analysed_seconds'] += s['analysed_seconds']
        out['pending_clips'] += s['clips']
        out['analysed_clips'] += s['analysed_clips']
        out['live_sources'] += 1
        if row['yield'] is not None:
            sums[row['region']] += row['yield']
            out['yield_observations'] += 1
        outcome = row.get('approved_outcome')
        if outcome:
            out['approved_outcome_sources'] += 1
            out['matched_approved_runs'] += outcome['matched_runs']
            out['observed_approved_seconds'] += outcome['observed_approved_seconds']
        prediction = row.get('yield_prediction') or {}
        if prediction.get('estimated_yield') is not None:
            out['historical_yield_samples'] += prediction['samples']
            out['forecast_sources'] += 1
            predictions[row['region']] += prediction['estimated_yield']
    for region, out in regions.items():
        n = out['yield_observations']
        out['mean_recent_yield'] = sums[region]/n if n else None
        n = out['forecast_sources']
        out['mean_predicted_yield'] = predictions[region]/n if n else None
        out['shortfall_seconds'] = max(0., out['target_pending_seconds']-out['pending_seconds'])
    for region, report in linguistic_report(rows, settings).items():
        regions[region]['linguistic'] = report
    return {'regions': regions, 'training_authorized': False}
