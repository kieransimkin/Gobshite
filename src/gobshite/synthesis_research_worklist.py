"""Local, bounded review worklists over existing scheduled analysis receipts.

Ranks provisional linguistic leads, not verified accent, speaker identity,
research authorization, corpus acceptance or training readiness.
"""
from collections import Counter, defaultdict
import math
import os
from pathlib import Path
import time

from . import synthesis_qualification as q
from . import synthesis_linguistic_coverage as linguistic

SCHEMA = 'gobshite.synthesis-research-review-worklist.v1'


def rank(candidates, targets, *, limit=32, approved_counts=None, approved_diversity=None, alias_gaps=None, timing_baseline=None):
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError('Bound review shortlist to 1–128 entries')
    pending = defaultdict(list)
    seen = set()
    for row in candidates:
        region = row['region']
        key = (row['collection_permission_sha256'], row['discovery_id'])
        if key in seen:
            raise ValueError('Duplicate discovery candidate')
        seen.add(key)
        pending[region].append(row)
    frequencies = {r: Counter(t for row in rows for t in row['target_hits'])
                   for r, rows in pending.items()}
    selected = defaultdict(Counter)
    for region, counts in (approved_counts or {}).items():
        selected[region].update(counts)
    from .synthesis_review_diversity import Priorities, AcousticPriorities, review_fields
    diversity = Priorities(approved_diversity)
    acoustic = AcousticPriorities()
    from .synthesis_word_timing import Priorities as TimingPriorities
    timing=TimingPriorities(timing_baseline)
    from .synthesis_vowel_occupancy import Priorities as VowelPriorities
    vowel=VowelPriorities()
    from .synthesis_target_diversity import ReviewLeads
    alias_leads = ReviewLeads(alias_gaps)
    from .synthesis_phonetic_leads import ReviewLeads as PhoneticLeads
    phonetic_leads = PhoneticLeads()
    from .synthesis_prosodic_leads import KINDS, WEIGHTS
    prosodic_leads = PhoneticLeads(field='prosodic_opportunities',kinds=KINDS,weights=WEIGHTS)
    source_counts = Counter()
    result = []
    # Fair rounds across regions, including those with no linguistic hits.
    # Within a region prioritize unmet target slots and rare provisional hits.
    while pending and len(result) < limit:
        for region in sorted(pending):
            if len(result) >= limit:
                break
            rows = pending[region]
            entries = targets.get(region, {})
            def score(row):
                hits = [t for t in row['target_hits']
                        if selected[region][t] < entries[t]['min_clips']]
                rarity = sum(1 / frequencies[region][t] for t in hits)
                diversity_score, _ = diversity.evaluate(row)
                acoustic_score, _ = acoustic.evaluate(row)
                timing_score, _ = timing.evaluate(row)
                vowel_score, _ = vowel.evaluate(row)
                alias_score, _ = alias_leads.evaluate(row)
                phone_score, _ = phonetic_leads.evaluate(row,entries,selected[region],(alias_gaps or {}).get(region,{}))
                prosody_score, _ = prosodic_leads.evaluate(row,entries,selected[region],(alias_gaps or {}).get(region,{}))
                return (-len(hits), -rarity, -alias_score, -(phone_score+prosody_score), -diversity_score, -acoustic_score, -timing_score, -vowel_score,
                        source_counts[row['collection_permission_sha256']],
                        row['expires_epoch'], row['discovery_id'],
                        row['collection_permission_sha256'])
            chosen = min(rows, key=score)
            rows.remove(chosen)
            if not rows:
                del pending[region]
            phone_score, phone_reasons = phonetic_leads.evaluate(chosen,entries,selected[region],(alias_gaps or {}).get(region,{}))
            phonetic_leads.select(chosen,phone_reasons)
            prosody_score, prosody_reasons = prosodic_leads.evaluate(chosen,entries,selected[region],(alias_gaps or {}).get(region,{}))
            prosodic_leads.select(chosen,prosody_reasons)
            selected[region].update(chosen['target_hits'])
            source_counts[chosen['collection_permission_sha256']] += 1
            score_value, reasons = diversity.evaluate(chosen)
            diversity.select(chosen)
            acoustic_score, acoustic_reasons = acoustic.evaluate(chosen)
            acoustic.select(chosen)
            timing_score,timing_reasons=timing.evaluate(chosen)
            timing.select(chosen)
            vowel_score,vowel_reasons=vowel.evaluate(chosen)
            vowel.select(chosen)
            alias_score, alias_reasons = alias_leads.evaluate(chosen)
            alias_leads.select(chosen)
            result.append({**chosen, 'priority':len(result)+1,
                'diversity_review_priority':round(score_value,4),
                'diversity_review_reasons':reasons,
                'acoustic_review_priority':round(acoustic_score,4),
                'acoustic_review_reasons':acoustic_reasons,
                'review_context_fields':review_fields(chosen),
                **({'vowel_review_priority':round(vowel_score,4),
                    'vowel_review_reasons':vowel_reasons} if vowel_reasons else {}),
                **({'timing_review_priority':round(timing_score,4),
                    'timing_review_reasons':timing_reasons} if timing_reasons else {}),
                **({'phonetic_review_priority':round(phone_score,4),
                    'phonetic_review_reasons':phone_reasons} if chosen.get('phonetic_opportunities') else {}),
                **({'prosodic_review_priority':round(prosody_score,4),
                    'prosodic_review_reasons':prosody_reasons} if chosen.get('prosodic_opportunities') else {}),
                **({'alias_review_priority':round(alias_score,4),
                    'alias_review_reasons':alias_reasons} if alias_gaps is not None else {})})
    return result


def build(plan_path, state, targets=None, *, limit=32, research_corpus=None,
          qualification_report=None, qualification_sha256=None, use_coverage_index=True):
    """Use pinned discovery metadata and optional approved corpus coverage."""
    from . import synthesis_collection_plan as plan
    from . import synthesis_schedule as schedule
    from .synthesis_pending import Pending

    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError('Bound review shortlist to 1–128 entries')
    pin, _, sources = plan.inventory(plan_path, state)
    regions = {row['region'] for row in sources}
    if targets is None:
        targets = sources[0].get('adaptive', {}).get('linguistic_targets', {})
        if targets:
            targets = linguistic.targets(targets, regions)
    else:
        targets = linguistic.targets(targets, regions)
    candidates, coverage, checks = [], [], []
    for row in sources:
        cfg = schedule.load(row['config'], state)
        if cfg['config_sha256'] != row['pin']:
            raise PermissionError('Collection source changed during worklist build')
        schedule._check(cfg)
        checks.append(cfg)
        source = {'region':row['region'], 'analysis_policy_sha256':row['pin'],
                  'collection_permission_sha256':cfg['permission_sha256']}
        path = Path(cfg['retention']['directory']) / 'discovery.sqlite'
        if path.is_symlink() or path.is_junction():
            raise ValueError('Invalid discovery registry location')
        if not path.exists():
            coverage.append({**source, 'scanned_clips':0, 'truncated':False, 'hits':{}})
            continue
        queue = Pending(cfg['retention'], permission_provider=lambda cfg=cfg: schedule._grant(cfg),
                        permission_sha256=cfg['permission_sha256'])
        queue.active()
        with queue.tx() as db:
            report = linguistic.scan(db, targets.get(row['region'], {}), row['pin'],
                                     queue.pin, include_candidates=True)
            queue.active()
        candidates.extend({**c, 'region':row['region']} for c in report.pop('candidates'))
        coverage.append({**source, **report})
    # A snapshot is not a lease. Revalidate all pins before returning it.
    if plan.inventory(plan_path, state)[0] != pin:
        raise PermissionError('Collection plan changed during worklist build')
    for cfg in checks:
        schedule._check(cfg)
    now = time.time()
    if any(not math.isfinite(c['expires_epoch']) or c['expires_epoch'] <= now
           for c in candidates):
        raise PermissionError('Discovery expired during worklist build; refresh')
    approved = None
    approved_diversity = None
    counts = None
    if type(use_coverage_index) is not bool:
        raise ValueError('Expected explicit coverage-index choice')
    if any(x is not None for x in (research_corpus, qualification_report, qualification_sha256)):
        from .synthesis_research_coverage import measure, baseline
        if use_coverage_index:
            from .synthesis_coverage_index import current as measure
        approved = measure(research_corpus, targets, qualification_report=qualification_report,
                           qualification_sha256=qualification_sha256)
        # An initial bounded refresh may be incomplete. Continue ordinary
        # discovery review while making the missing baseline explicit.
        counts = None if (approved['truncated'] or approved['excluded_other_qualification']) else baseline(approved, targets)
        # The corpus scan can take time; recheck the live discovery inputs.
        if plan.inventory(plan_path, state)[0] != pin:
            raise PermissionError('Collection plan changed during corpus scan')
        for cfg in checks:
            schedule._check(cfg)
        now = time.time()
        if any(c['expires_epoch'] <= now for c in candidates):
            raise PermissionError('Discovery expired during corpus scan; refresh')
        if counts is not None:
            approved_diversity = approved.get('diversity')
    elif sources[0].get('research_corpus') is not None:
        # Reuse the plan's existing private corpus binding by default.
        from .synthesis_collection_feedback import current
        try:
            approved, counts = current(sources[0]['research_corpus'], targets)
            if counts is not None:
                approved_diversity = approved.get('diversity')
        except (ValueError, PermissionError, OSError, KeyError, TypeError):
            approved = {'status':'unavailable','feedback_applied':False}
            counts = None
        if plan.inventory(plan_path, state)[0] != pin:
            raise PermissionError('Collection plan changed during corpus scan')
        for cfg in checks:
            schedule._check(cfg)
        now = time.time()
        if any(c['expires_epoch'] <= now for c in candidates):
            raise PermissionError('Discovery expired during corpus scan; refresh')
    from .synthesis_target_diversity import feedback_gaps
    alias_gaps = feedback_gaps(approved,targets,q.digest(targets)) if counts is not None else None
    from .synthesis_timing_feedback import baseline as timing_feedback
    timing_baseline = timing_feedback(approved,q.digest(targets)) if counts is not None else {}
    shortlist = rank(candidates, targets, limit=limit, approved_counts=counts,
                     approved_diversity=approved_diversity,alias_gaps=alias_gaps,timing_baseline=timing_baseline)
    result = {'schema':SCHEMA, 'plan_sha256':pin, 'targets_sha256':q.digest(targets),
            'created_epoch':now, 'purpose':'local-review-prioritisation',
            'scanned_clips':len(candidates), 'truncated':len(candidates)>len(shortlist)
                or any(c['truncated'] for c in coverage),
            'coverage':coverage, 'candidates':shortlist,
            'training_authorized':False, 'research_eligibility_verified':False}
    if approved is not None:
        result['approved_corpus_coverage'] = approved
        result['approved_corpus_feedback_applied'] = counts is not None
        result['diversity_feedback_applied'] = approved_diversity is not None
        result['target_alias_feedback_applied'] = alias_gaps is not None
        result['word_timing_feedback_applied'] = bool(timing_baseline)
    return result


def save_snapshot(destination, report):
    """Write a fresh private snapshot; caller must select protected storage.

    The caller owns expiry/deletion of snapshots. No audio or transcripts
    are included. This file is not a grant or an input to automatic promotion.
    """
    from .synthesis_corpus import encoded
    dest = Path(destination)
    if (not dest.is_absolute() or dest.exists() or dest.is_symlink()
            or dest.is_junction() or not dest.parent.is_dir()
            or dest.parent.resolve() != dest.parent):
        raise ValueError('Choose a fresh absolute path in private review storage')
    if report.get('schema') != SCHEMA or report.get('training_authorized') is not False:
        raise ValueError('Invalid review worklist')
    raw = encoded(report).encode('utf-8')
    if len(raw) > 1024**2:
        raise ValueError('Bound review worklist snapshot size')
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        dest.unlink()
        raise
    return q.digest(report)
