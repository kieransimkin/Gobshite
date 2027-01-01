"""Host-local, region-balanced scheduling of explicitly permissioned sources."""
from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
import re
import sys
import time

from . import synthesis_qualification as q
from . import synthesis_schedule as schedule
from . import synthesis_collection_metrics as metrics
from . import synthesis_collection_observations as observations
from .synthesis_pending import Pending, limits

ENV = 'GOBSHITE_SYNTHESIS_COLLECTION_PLAN'
SCHEMA = 'gobshite.synthesis-collection-plan.v1'
STATUS = 'gobshite.synthesis-collection-plan-status.v1'
FILENAME = 'synthesis-collection-plan.json'
COVERAGE = 'synthesis-collection-coverage.json'
COVERAGE_SCHEMA = 'gobshite.synthesis-collection-coverage.v1'
REGION = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
MIN_PCM = 3*24000*2  # smallest eligible native mono discovery region


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def input_path(raw):
    """Protect a named input even when its grant has been removed."""
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise ValueError('Expected absolute collection input path')
    p = Path(raw)
    if p.resolve() != p or p.is_symlink() or p.is_junction():
        raise ValueError('Collection inputs must use canonical paths')
    return p


def inventory(path, state):
    path = schedule.local(str(path))
    state = schedule.local(str(state), directory=True)
    plan = schedule.read_permission(path)
    if (not isinstance(plan, dict) or not {'schema','interval_seconds','sources'} <= set(plan) or not set(plan) <= {'schema','interval_seconds','sources','adaptive','research_corpus','study'}
            or plan['schema'] != SCHEMA or type(plan['interval_seconds']) is not int
            or not 60 <= plan['interval_seconds'] <= 3600
            or not isinstance(plan['sources'], list) or not 1 <= len(plan['sources']) <= 32):
        raise ValueError('Invalid bounded collection plan')
    protected = [path]
    writers = [state.parent]
    directories = set()
    configs = set()
    grants = set()
    rows = []
    for entry in plan['sources']:
        if (not isinstance(entry, dict) or set(entry) != {'region','config','config_sha256'}
                or not isinstance(entry['region'], str) or not REGION.fullmatch(entry['region'])):
            raise ValueError('Require explicit source target region and pinned schedule')
        pin = q.sha(entry['config_sha256'])
        config = schedule.local(entry['config'])
        if config in configs:
            raise ValueError('Duplicate source configuration')
        configs.add(config)
        raw = schedule.read_permission(config)
        if (not isinstance(raw, dict) or raw.get('schema') != schedule.SCHEMA
                or q.digest(raw) != pin or 'retention' not in raw):
            raise PermissionError('Source config changed or lacks explicit retention')
        grant_pin = q.sha(raw['permission_sha256'])
        if grant_pin in grants:
            raise ValueError('Duplicate source collection grant')
        grants.add(grant_pin)
        directory = limits(raw['retention'])
        scratch = schedule.local(raw['scratch_root'], directory=True)
        if directory in directories:
            raise ValueError('Use separate grant-bound discovery directories')
        directories.add(directory)
        writers.extend((directory, scratch))
        event_path = schedule.local(raw['event_config'])
        event = schedule.read_permission(event_path)
        if q.digest(event) != raw['event_config_sha256']:
            raise PermissionError('Pinned event configuration changed')
        protected.extend((config, input_path(raw['permission']), event_path, input_path(event['path'])))
        if 'programme_schedule' in raw:
            binding = raw['programme_schedule']
            if isinstance(binding,dict) and set(binding)=={'path','sha256'}:
                protected.append(input_path(binding['path']))
            else:
                from .synthesis_programme_feed import binding as validate_feed
                validate_feed(binding)
        if 'analysis' in raw:
            a = raw['analysis']
            protected.extend(input_path(p) for p in (a['asr']['model'], a['diarizer']['segmentation'],
                a['diarizer']['embedding'], a['quality']['model_path'], a['phones']['path'], a['lexicon']))
        slot = q.digest({'config': str(config)})
        rows.append({'region': entry['region'], 'config': config, 'pin': pin, 'slot': slot})
    # Shared *identical* scratch roots are safe: only one child uses a unique
    # temporary directory at a time. No overlap with any queue or input.
    if any(overlaps(w, p) for w in writers for p in protected):
        raise ValueError('Keep all collection writers separate from protected inputs')
    for i, left in enumerate(writers):
        for right in writers[i+1:]:
            if overlaps(left, right) and (left != right or left in directories or left == state.parent):
                raise ValueError('Overlapping collection writer directories')
    regions = {r['region'] for r in rows}
    adaptive = metrics.policy(plan.get('adaptive', metrics.defaults(regions)), regions)
    # Ordinary plans acquire bundled targets automatically. A declared
    # comparison must retain its explicitly configured target inventory.
    if 'linguistic_targets' not in adaptive and plan.get('study') is None:
        from . import synthesis_regional_targets as regional
        pilot, manifest = regional.build(regions)
        adaptive = {**adaptive, 'linguistic_targets':pilot}
        target_provenance = regional.summary(manifest)
    else:
        target_provenance = {'policy':'explicit' if 'linguistic_targets' in adaptive else 'study-no-targets',
                             'targets_sha256':q.digest(adaptive.get('linguistic_targets',{}))}
    research = None
    if 'research_corpus' in plan:
        obj = plan['research_corpus']
        if (not isinstance(obj, dict) or set(obj) != {'registry','qualification','qualification_sha256'}
                or not adaptive.get('linguistic_targets')):
            raise ValueError('Research corpus binding needs a registry, qualification and linguistic targets')
        registry = input_path(obj['registry'])
        qualification = input_path(obj['qualification'])
        q.sha(obj['qualification_sha256'])
        # The registry is a writer (index and SQLite journal). Keep its
        # dedicated directory away from all other writers and private inputs.
        if any(overlaps(registry.parent, p) for p in (*writers, *protected, qualification)):
            raise ValueError('Keep research registry directory separate from collection paths')
        if any(overlaps(qualification, p) for p in writers):
            raise ValueError('Keep qualification outside collection writer trees')
        research = {'registry':registry, 'qualification':qualification,
                    'qualification_sha256':obj['qualification_sha256']}
    declared = observations.study(plan.get('study'))
    comparable = dict(plan)
    if declared is not None:
        comparable['study'] = {k:v for k,v in declared.items() if k!='arm'}
    comparison_pin = q.digest(comparable)
    for row in rows:
        row['adaptive'] = adaptive
        row['target_provenance'] = target_provenance
        row['study'] = declared
        row['comparison_sha256'] = comparison_pin
        if research is not None:
            row['research_corpus'] = research
    return q.digest(plan), plan['interval_seconds'], rows


def capacity(cfg):
    """Avoid capturing more audio into a full queue without analysis backlog."""
    path = Path(cfg['retention']['directory']) / 'discovery.sqlite'
    if not path.exists():
        return True
    queue = Pending(cfg['retention'], permission_provider=lambda: schedule._grant(cfg),
                    permission_sha256=cfg['permission_sha256'])
    room, backlog = queue.capacity()
    return room or ('analysis' in cfg and backlog)


def live_stats(cfg, entries=None):
    """Count live provisional material; linguistic scans return target IDs and counts only."""
    schedule._check(cfg)
    path = Path(cfg['retention']['directory'])/'discovery.sqlite'
    if path.is_symlink() or path.is_junction():
        raise ValueError('Invalid discovery registry location')
    if not path.exists():
        return {'clips':0, 'seconds':0., 'analysed_clips':0,
                'analysed_seconds':0., 'logical_bytes':0}
    queue = Pending(cfg['retention'], permission_provider=lambda: schedule._grant(cfg),
                    permission_sha256=cfg['permission_sha256'])
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        result = metrics.queue_stats(db)
        if entries:
            from .synthesis_linguistic_coverage import scan
            result['linguistic'] = scan(db, entries, cfg['config_sha256'], cfg['permission_sha256'])
        queue.active()
    return result


def timestamps(path, pin):
    if not path.exists():
        return 0., 0.
    if path.is_symlink() or path.is_junction():
        raise ValueError('Invalid collection status location')
    old = schedule.read_permission(path)
    if (old.get('schema') != schedule.STATUS or old.get('config_sha256') != pin
            or old.get('status') not in ('running','waiting','blocked')):
        raise ValueError('Changed or invalid source status')
    a, b = old['started_epoch'], old.get('finished_epoch', old['started_epoch'])
    if any(type(v) not in (int,float) or not math.isfinite(v) or not 0 <= v < 10**11 for v in (a,b)) or b < a:
        raise ValueError('Invalid collection timestamps')
    return a, b


class CollectionPlan:
    """One source per idle boundary; prefer the least recently served region."""
    def __init__(self, state, *, config):
        self.state = Path(state).resolve()
        self.config = str(config)
        self.path = self.state/FILENAME
        self.next_check = 0.

    def bind(self, pin):
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Invalid collection plan status location')
        expected = {'schema': STATUS, 'plan_sha256': pin, 'training_authorized': False}
        if self.path.exists():
            if schedule.read_permission(self.path) != expected:
                raise PermissionError('Collection plan changed; inspect and archive binding while stopped')
        else:
            # Do not bypass an existing single-source reservation on migration.
            if (self.state/schedule.FILENAME).exists():
                raise PermissionError('Inspect/archive single-source status before switching plans')
            schedule.save_json(self.path, expected)

    def adaptive_candidates(self, candidates, settings, pin, now, cancelled, research=None, *, arm='adaptive'):
        coverage = []
        eligible = []
        children = {}
        histories = {}
        from .synthesis_diversity import source_key
        for row, child, started in candidates:
            if cancelled():
                return []
            try:
                cfg = schedule.load(row['config'], self.state)
                if cfg['config_sha256'] != row['pin']:
                    raise PermissionError('Source config changed')
                stats = live_stats(cfg, settings.get('linguistic_targets', {}).get(row['region']))
                observed = None
                prediction = None
                samples = []
                history_status = 'not-started'
                if child.path.exists():
                    old = schedule.read_permission(child.path)
                    if old.get('status') == 'waiting':
                        try:
                            result = schedule.validate_result(old.get('counts'), cfg)
                            if result['status'] != 'cancelled':
                                observed = metrics.recent_yield(result)
                        except (ValueError, KeyError, TypeError):
                            pass
                    history_status = 'invalid'
                    try:
                        from . import synthesis_yield_history as history
                        samples = history.from_status(old,cfg,now=now)
                        history_status = 'available'
                        # Earlier successful observations survive a blocked or
                        # uncertain latest run; do not rank that run as a success.
                        if old.get('status') == 'waiting':
                            prediction = history.forecast(samples,now)
                    except (ValueError, KeyError, TypeError):
                        samples = []
                        history_status = 'invalid'
                histories[row['slot']] = {'policy':row['pin'], 'grant':cfg['permission_sha256'],
                    'region':row['region'], 'history':samples, 'history_status':history_status,
                    'source_key':source_key(cfg['grant']['source_id'])}
                entry = {'slot':row['slot'], 'region':row['region'],
                         'started':started, 'yield':observed, 'stats':stats,
                         'yield_prediction':prediction}
                coverage.append(entry)
                children[row['slot']] = (row, child, started)
                due = child.prior(cfg)
                if (due is None or now >= due) and capacity(cfg):
                    eligible.append(entry)
            except Exception as exc:
                print(f'gobshite: coverage source deferred ({type(exc).__name__})', file=sys.stderr, flush=True)
        if cancelled():
            return []
        approved_counts = None
        alias_gaps = None
        timing_baseline = {}
        research_status = None
        efficiency_outcomes = None
        if research is not None:
            try:
                from .synthesis_collection_feedback import current
                research_status, approved_counts = current(research, settings['linguistic_targets'],
                                                          sources=histories, as_of=now)
                recorded_outcomes = research_status.pop('source_outcomes', None)
                outcomes = recorded_outcomes or {}
                shares = research_status.pop('source_shares', {})
                for entry in coverage:
                    entry['approved_outcome'] = outcomes.get(entry['slot'])
                    entry['approved_source_share'] = shares.get(entry['slot'])
                if research_status.get('feedback_applied') is True and approved_counts is not None:
                    efficiency_outcomes = recorded_outcomes
                    from .synthesis_target_diversity import feedback_gaps
                    alias_gaps = feedback_gaps(research_status,settings['linguistic_targets'],
                                               q.digest(settings['linguistic_targets']))
                    from .synthesis_timing_feedback import baseline as timing_feedback
                    timing_baseline = timing_feedback(research_status,q.digest(settings['linguistic_targets']))
            except Exception as exc:
                # Coverage is advisory, not authorization. Independent source
                # grants, capacity and cadence still determine eligibility.
                research_status = {'status':'unavailable','feedback_applied':False}
                print(f'gobshite: research coverage deferred ({type(exc).__name__})',
                      file=sys.stderr, flush=True)
        if cancelled():
            return []
        path = self.state/COVERAGE
        if path.is_symlink() or path.is_junction():
            raise ValueError('Invalid collection coverage location')
        from .youtube_audio import load_json as load_coverage
        previous = load_coverage(path) if path.exists() else {}
        if path.exists() and previous.get('schema') != COVERAGE_SCHEMA:
            raise ValueError('Refusing to overwrite unrelated collection report')
        report = {'schema':COVERAGE_SCHEMA, 'plan_sha256':pin, 'as_of_epoch':now,
                  **metrics.coverage_report(coverage, settings)}
        if candidates and 'target_provenance' in candidates[0][0]:
            report['target_provenance'] = candidates[0][0]['target_provenance']
        if research_status is not None:
            report['research_corpus'] = research_status
        from . import synthesis_collection_efficiency as efficiency
        try:
            report['efficiency'] = efficiency.report(histories, settings['target_pending_seconds'],
                                                      now=now, outcomes=efficiency_outcomes)
        except (ValueError, KeyError, TypeError):
            # Advisory reporting cannot prevent independently eligible capture.
            report['efficiency'] = {'schema':efficiency.SCHEMA, 'status':'unavailable',
                                    'training_authorized':False}
        if research_status is not None and research_status.get('feedback_applied') is True:
            from .youtube_efficiency_feedback import refresh
            audit = refresh(self.state,pin,research,previous.get('youtube_efficiency'),now,cancelled,
                            outcomes=research_status.get('youtube_publisher_outcomes'))
            if audit is not None:
                report['youtube_efficiency'] = audit
        if cancelled():
            return []
        schedule.save_json(path, report, overwrite=path.exists())
        if arm == 'rotation':
            latest = defaultdict(float)
            for entry in coverage:
                latest[entry['region']] = max(latest[entry['region']],entry['started'])
            ranked = sorted(eligible,key=lambda r:(latest[r['region']],r['started'],r['region'],r['slot']))
        else:
            ranked = metrics.rank(eligible, coverage, settings, now, approved_counts=approved_counts,
                                  alias_gaps=alias_gaps,timing_baseline=timing_baseline)
        return [children[r['slot']] for r in ranked]

    def tick(self, release_model, *, stopping=lambda: False):
        if stopping() or time.monotonic() < self.next_check:
            return False
        self.next_check = time.monotonic()+60
        try:
            pin, interval, rows = inventory(self.config, self.state)
            self.bind(pin)
        except Exception as exc:
            print(f'gobshite: collection plan blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
            return False
        def cancelled():
            if stopping():
                return True
            try:
                return q.digest(schedule.read_permission(Path(self.config))) != pin
            except Exception:
                return True
        now = time.time()
        regional = defaultdict(float)
        candidates = []
        last_finish = 0.
        for row in rows:
            child = schedule.SynthesisSchedule(self.state, config=row['config'], expected_config_sha256=row['pin'])
            child.path = self.state/f"synthesis-source-{row['slot']}.json"
            try:
                started, finished = timestamps(child.path, row['pin'])
                regional[row['region']] = max(regional[row['region']], started)
                last_finish = max(last_finish, finished)
                candidates.append((row, child, started))
            except Exception as exc:
                print(f'gobshite: collection source status blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
        if now < last_finish+interval:
            return False
        declared = rows[0]['study']
        if declared is not None:
            try:
                ledger = observations.Ledger(self.state/observations.FILENAME)
                recorded = ledger.read() if ledger.path.exists() else []
                selected = [r for r in recorded if r['plan_sha256']==pin]
                known = {(r['source_slot_sha256'],r['started_epoch']) for r in selected}
                for row,child,started in candidates:
                    if child.path.exists() and (row['slot'],started) not in known:
                        raise ValueError('Study source status lacks a matching observation')
                if len(candidates)!=len(rows):
                    raise ValueError('Study has invalid source status')
                progress = observations.study_progress(recorded,pin,declared,rows[0]['comparison_sha256'])
                if progress['status']!='insufficient-exposure':
                    print(f"gobshite: collection study halted ({progress['status']})",file=sys.stderr,flush=True)
                    return False
            except Exception as exc:
                print(f'gobshite: collection study blocked ({type(exc).__name__})',file=sys.stderr,flush=True)
                return False
        if 'adaptive' in rows[0]:
            try:
                candidates = self.adaptive_candidates(candidates, rows[0]['adaptive'], pin, now, cancelled,
                                                      research=rows[0].get('research_corpus'),
                                                      arm=(rows[0]['study'] or {}).get('arm','adaptive'))
            except Exception as exc:
                print(f'gobshite: adaptive collection blocked ({type(exc).__name__})', file=sys.stderr, flush=True)
                return False
        else:
            candidates.sort(key=lambda x: (regional[x[0]['region']], x[2], x[0]['region'], x[0]['slot']))
        for row, child, _ in candidates:
            if cancelled():
                return False
            try:
                cfg = schedule.load(row['config'], self.state)
                if cfg['config_sha256'] != row['pin']:
                    raise PermissionError('Source config changed')
                due = child.prior(cfg)
                if (due is not None and now < due) or not cfg['valid_from_epoch'] <= now < cfg['expires_epoch']:
                    continue
                schedule._check(cfg)
                if not capacity(cfg):
                    continue
                ledger = observations.Ledger(self.state/observations.FILENAME)
                ctx = observations.context(pin,row['comparison_sha256'],row['slot'],row['region'],row['study'])
                def observe(cfg, status):
                    ledger.record(observations.observation(ctx,cfg,status))
                child.observer = observe
                if child.tick(release_model, stopping=cancelled):
                    return True
            except Exception as exc:
                # A revoked grant, full/blocked queue or failed source is not
                # a reason to discard other independently authorised sources.
                print(f'gobshite: collection source deferred ({type(exc).__name__})', file=sys.stderr, flush=True)
        return False
