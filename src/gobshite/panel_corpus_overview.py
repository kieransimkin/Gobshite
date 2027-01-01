"""Read-only operator overview of the existing incremental research index.

Counts are historical decisions or cached coverage, never export permission.
Do not refresh, migrate, hash audio, or expose individual identities here.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json

from . import panel_pending_corpus as pending
from . import synthesis_coverage_index as index
from . import synthesis_research_coverage as coverage
from . import synthesis_linguistic_coverage as linguistic
from . import synthesis_qualification as q
from .synthesis_diversity import Diversity
from .synthesis_speech_metrics import Metrics

SCHEMA='gobshite.panel-corpus-overview.v1'
MAX_ROWS=5000
MAX_INDEX_BODY=64*1024
MAX_POLICY_BODY=1024**2
MAX_INDEX_BYTES=16*1024**2
STATES=('pending','approved','rejected')
CATEGORIES=('counted','stale','other','unassigned')


def overview(path):
    with pending.read_registry(path) as db:
        counts={k:0 for k in STATES}
        for decision,count in db.execute('SELECT decision,count(*) FROM clips GROUP BY decision'):
            if decision not in counts:
                raise ValueError('Unknown corpus decision')
            counts[decision]=count
        result=dict(schema=SCHEMA,decisions=counts,coverage=None,coverage_state='legacy-registry',
                    export_authorized=False,training_authorized=False)
        if db.execute('PRAGMA user_version').fetchone()[0]==2:
            return result
        index.check_schema(db)
        result['coverage_state']='uninitialized'
        raw=db.execute('SELECT length(CAST(body AS BLOB)) FROM coverage_policy WHERE id=1').fetchone()
        if raw is None:
            if db.execute('SELECT 1 FROM coverage_entries LIMIT 1').fetchone() is not None:
                raise ValueError('Unbound coverage index')
            return result
        if not 0<raw[0]<=MAX_POLICY_BODY:
            raise ValueError('Invalid coverage policy size')
        policy,inventory=index.unpack_policy(json.loads(db.execute('SELECT body FROM coverage_policy WHERE id=1').fetchone()[0]))
        if (not isinstance(policy,dict) or set(policy)!={'schema','targets_sha256','profiles_sha256','qualification_sha256'}
                or policy['schema'] not in (index.SCHEMA,*index.LEGACY_SCHEMAS)):
            raise ValueError('Invalid coverage policy')
        for key in ('targets_sha256','profiles_sha256','qualification_sha256'):
            q.sha(policy[key])
        profiles=coverage.profiles()
        # Never interpret old entries using a changed attribution schema or
        # regional inventory; the normal host refresh owns policy migration.
        if policy['schema']!=index.SCHEMA or q.digest(profiles)!=policy['profiles_sha256']:
            result['coverage_state']='stale-policy'
            return result
        result['coverage_state']='available'
        regions={v['region'].lower().replace(' ','-') for v in profiles.values() if v['kind']=='regional-target'}
        if inventory is not None:
            linguistic.targets(inventory,regions)
        diversity=Diversity(regions)
        metrics=defaultdict(Metrics)
        hits=defaultdict(lambda:{'reviewed':Counter(),'provisional':Counter()})
        classified=Counter({k:0 for k in CATEGORIES})
        indexed=db.execute("""SELECT count(*) FROM clips c JOIN coverage_entries i
            ON i.clip_id=c.id WHERE c.decision='approved'""").fetchone()[0]
        if indexed>counts['approved']:
            raise ValueError('Invalid index count')
        scanned=used=0
        now=datetime.now(timezone.utc)
        rows=db.execute("""SELECT i.clip_id,i.expires_utc,g.revoked,g.id AS active_grant,
            i.grant_id,c.grant_id AS clip_grant,length(CAST(i.body AS BLOB)) AS size
            FROM coverage_entries i JOIN clips c ON c.id=i.clip_id
            LEFT JOIN grants g ON g.id=i.grant_id
            WHERE c.decision='approved' ORDER BY i.clip_id LIMIT ?""",(MAX_ROWS,))
        for row in rows:
            size=row['size']
            if not 0<size<=MAX_INDEX_BODY:
                raise ValueError('Invalid coverage entry size')
            if used+size>MAX_INDEX_BYTES:
                break
            if row['grant_id']!=row['clip_grant']:
                raise ValueError('Coverage grant differs')
            # Do not expose grant IDs or evidence. Missing grants are not live.
            item=json.loads(db.execute('SELECT body FROM coverage_entries WHERE clip_id=?',(row['clip_id'],)).fetchone()[0])
            if item.get('status') not in CATEGORIES:
                raise ValueError('Unknown coverage status')
            expiry=datetime.fromisoformat(row['expires_utc'])
            if expiry.utcoffset() is None:
                raise ValueError('Invalid coverage expiry')
            used+=size
            scanned+=1
            if row['active_grant'] is None or row['revoked'] is not None or expiry<=now or item['status']=='stale':
                classified['stale']+=1
                continue
            status=item['status']
            classified[status]+=1
            if status!='counted':
                continue
            region=item['region']
            if region not in regions:
                raise ValueError('Unknown indexed region')
            if inventory is not None and region not in inventory:
                raise ValueError('Indexed region outside bound target inventory')
            seconds=item['seconds']
            diversity.add(region,seconds,item['diversity'])
            metrics[region].add(item.get('speech_metrics'),seconds)
            for category in ('reviewed','provisional'):
                ids=item[category]
                if (not isinstance(ids,list) or len(ids)>32 or len(set(ids))!=len(ids)
                        or any(not isinstance(v,str) or not linguistic.IDENT.fullmatch(v) for v in ids)):
                    raise ValueError('Invalid indexed target hits')
                if inventory is not None and any(v not in inventory[region] or
                        (inventory[region][v]['kind']=='phrase')!=(category=='reviewed') for v in ids):
                    raise ValueError('Indexed hit differs from bound target inventory')
                hits[region][category].update(ids)
                if len(hits[region][category])>32:
                    raise ValueError('Too many distinct indexed targets')
        region_rows=[]
        for region,data in sorted(diversity.report().items()):
            # A zero in this bounded cached projection is not a target deficit.
            if not data['approved_clips']:
                continue
            region_rows.append(dict(region=region,clips=data['approved_clips'],seconds=data['approved_seconds'],
                speaker_diversity=data['reviewed_speaker_aliases'],source_diversity=data['source_ids'],
                source_kind_seconds=data['source_kind_seconds'],
                reviewed_context_seconds=data['reviewed_context_seconds'],
                reviewed_phrase_hits=dict(sorted(hits[region]['reviewed'].items())),
                provisional_acoustic_hits=dict(sorted(hits[region]['provisional'].items()))))
        result['coverage']=dict(policy_sha256=q.digest(policy),qualification_sha256=policy['qualification_sha256'],
            indexed_approved=indexed,unindexed_approved=counts['approved']-indexed,scanned_indexed=scanned,
            unscanned_indexed=indexed-scanned,categories=dict(classified),
            truncated=scanned<indexed or indexed<counts['approved'],
            regions=region_rows,as_of_utc=now.isoformat(),
            acoustic_matches_verified=False,live_export_checks_performed=False)
        result['coverage']['target_coverage']=project_targets(policy,inventory,result['coverage'])
        result['coverage']['reviewed_speech_metrics']=[dict(region=region,**metric.report())
            for region,metric in sorted(metrics.items())]
        return result


def project_targets(policy,inventory,view):
    """Zero hits are measurable only for a complete, single-policy scan."""
    result=dict(state='not-bound',targets_sha256=policy['targets_sha256'],regions=[])
    if inventory is None:
        return result
    complete=not view['truncated'] and view['categories']['other']==0
    result['state']='available' if complete else 'partial'
    observed={r['region']:r for r in view['regions']}
    for region,entries in sorted(inventory.items()):
        row=observed.get(region,{})
        targets=[]
        for key,t in sorted(entries.items()):
            phrase=t['kind']=='phrase'
            hits=row.get('reviewed_phrase_hits' if phrase else 'provisional_acoustic_hits',{}).get(key,0)
            targets.append(dict(id=key,kind=t['kind'],count_basis='reviewed-transcript' if phrase else 'provisional-acoustic',
                target_clips=t['min_clips'],observed_clips=hits,
                shortfall_clips=max(0,t['min_clips']-hits) if complete else None))
        result['regions'].append(dict(region=region,targets=targets))
    return result


def dispatch(path,req):
    if req!={'operation':'corpus-overview'}:
        raise ValueError('Unknown corpus overview request')
    return overview(path)
