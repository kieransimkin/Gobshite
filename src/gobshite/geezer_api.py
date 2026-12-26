"""Authenticated private registry resources, separate from the job history."""
from .daemon_ops import workspace_path

ROUTES = {
    'GET /v1/geezers': 'List nominations and current certification summaries; optional dialect',
    'POST /v1/geezers': 'Nominate a contributor alias',
    'GET /v1/geezers/certifications': 'List certifications; optional speaker',
    'POST /v1/geezers/{speaker}/certifications': 'Certify a nominated dialect',
    'DELETE /v1/geezers/certifications/{id}': 'Withdraw certification',
    'GET /v1/geezers/grants': 'List source permissions; optional speaker',
    'POST /v1/geezers/grants': 'Record explicit source training rights',
    'DELETE /v1/geezers/grants/{id}': 'Revoke source permission',
    'GET /v1/geezers/samples': 'Page sample metadata; speaker, dialect, status, after, limit',
    'POST /v1/geezers/samples': 'Ingest an attributed, permitted transcript segment',
    'GET /v1/geezers/samples/{id}': 'Read sample and current review',
    'POST /v1/geezers/samples/{id}/review': 'Review a sample and optionally record a neutral counterpart',
    'DELETE /v1/geezers/samples/{id}': 'Erase sample text and retain a deduplication tombstone',
    'POST /v1/geezers/audit': 'Revalidate an unchanged export against current rights and review revisions',
    'POST /v1/geezers/export': 'Export approved speech or pending paired rows into workspace',
}


def dispatch(service, method, path, q, body):
    r = service.geezers
    tail = path.removeprefix('/v1/geezers')
    if method == 'GET' and tail == '/schema' and not q:
        return 200, {'routes': ROUTES}
    if method == 'GET' and not tail and set(q) <= {'dialect'}:
        return 200, r.list(**q)
    if method == 'POST' and not tail and not q:
        return 201, r.nominate(**body())
    if method == 'GET' and tail in ('/certifications','/grants') and set(q) <= {'speaker'}:
        return 200, (r.certifications if tail=='/certifications' else r.grants)(**q)
    if method == 'POST' and tail == '/grants' and not q:
        return 201, r.grant(**body())
    if method == 'GET' and tail == '/samples' and set(q) <= {'speaker','dialect','status','after','limit'}:
        return 200, r.samples(**{k:int(v) if k in ('after','limit') else v for k,v in q.items()})
    if method == 'POST' and tail == '/samples' and not q:
        return 200, r.ingest(**body())
    if method == 'POST' and tail in ('/export','/audit') and not q:
        values = body(); path = values.pop('path')
        with service.idle_files():
            result = (r.export if tail=='/export' else r.audit)(workspace_path(service.root,path),**values)
        return (201 if tail=='/export' else 200), {**result,'path':path}
    parts=tail.split('/')[1:]
    if not q and len(parts)==2 and parts[1]=='certifications' and method=='POST':
        return 201,r.certify(parts[0],**body())
    if not q and len(parts)==2 and method=='DELETE' and parts[0] in ('certifications','grants','samples'):
        return 200,{'certifications':r.withdraw,'grants':r.revoke,'samples':r.delete}[parts[0]](parts[1])
    if not q and len(parts)==2 and method=='GET' and parts[0]=='samples':
        return 200,r.sample(parts[1])
    if not q and len(parts)==3 and parts[0]=='samples' and parts[2]=='review' and method=='POST':
        return 200,r.review(parts[1],**body())
    raise FileNotFoundError('Unknown registry resource')
