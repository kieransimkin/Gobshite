"""Approved media acquisition and explicitly attributed StemLab turn batches.

The host inventory is trusted operator configuration, never a REST input.
Only exact, size/hash-pinned PCM WAV assets are accepted. No website scraping,
voice identification, private-account access or arbitrary URL fetch endpoint.
"""
from contextlib import closing, contextmanager
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
import tempfile
import time
from urllib.parse import urlsplit
import wave

from .daemon_ops import workspace_path
from .geezers import canonical, key, now, text

MAX_BYTES=128*1024*1024
MAX_TURNS=32


def acquire_params(values):
    if set(values)!={'asset_key','item_id','grant_id'}:
        raise ValueError('Expected approved asset key, publication and grant')
    return {k:key(v) for k,v in values.items()}


def turn_params(root, values):
    required={'asset_id','asr_model','dialect','era','register','material_kind','turns'}
    if required-set(values) or set(values)-required-{'device','year','vad_mode'}:
        raise ValueError('Expected an approved asset and reviewed speaker turns')
    p=dict(values); key(p['asset_id'])
    if not workspace_path(root,p['asr_model']).is_dir(): raise FileNotFoundError('Local ASR model required')
    p.setdefault('device','cpu'); p.setdefault('vad_mode','speech')
    if p['device'] not in ('cpu','cuda') or p['vad_mode'] not in ('speech','full'):
        raise ValueError('Invalid StemLab settings')
    from .style import Style
    Style(dialect=p['dialect'],era=p['era'],register=p['register'],year=p.get('year'))
    if p['material_kind'] not in ('conversation','interview','performance','literary','reconstruction','social-post'):
        raise ValueError('Invalid material kind')
    turns=p['turns']
    if not isinstance(turns,list) or not 1<=len(turns)<=MAX_TURNS:
        raise ValueError('Expected 1–32 annotated turns')
    last=0
    for t in turns:
        if not isinstance(t,dict) or not {'start_ms','end_ms','speaker_confirmed','attribution_evidence'}<=set(t) or set(t)-{'start_ms','end_ms','speaker_confirmed','attribution_evidence','clip_grant_id'}:
            raise ValueError('Explicit turn attribution required')
        if 'clip_grant_id' in t: key(t['clip_grant_id'])
        a,b=t['start_ms'],t['end_ms']
        if type(a) is not int or type(b) is not int or not last<=a<b<=86400000 or b-a>120000:
            raise ValueError('Turns must be ordered, non-overlapping and at most 120 seconds')
        if t['speaker_confirmed'] is not True: raise PermissionError('Speaker must be confirmed per turn')
        text(t['attribution_evidence'],'speaker evidence',900); last=b
    if sum(t['end_ms']-t['start_ms'] for t in turns)>600000:
        raise ValueError('At most ten minutes of speech per job')
    return p


def inventory(asset_key, *, filename=None):
    path=Path(filename or os.environ.get('GOBSHITE_MEDIA_INVENTORY',''))
    if not path.is_absolute() or not path.is_file():
        raise PermissionError('Host-approved media inventory is not configured')
    with path.open('rb') as f: raw=f.read(512*1024+1)
    if len(raw)>512*1024: raise ValueError('Media inventory too large')
    obj=json.loads(raw)
    if obj.get('schema')!='gobshite.approved-media.v1' or not isinstance(obj.get('assets'),dict):
        raise ValueError('Invalid media inventory')
    record=obj['assets'].get(asset_key)
    if not isinstance(record,dict) or set(record)!={'item_id','sha256','bytes','locator','access_evidence'}:
        raise PermissionError('Asset is not in the approved inventory')
    key(record['item_id']); text(record['access_evidence'],'media access evidence',2000)
    digest=record['sha256']; size=record['bytes']
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest) or type(size) is not int or not 44<size<=MAX_BYTES:
        raise ValueError('Expected exact media hash and bounded byte count')
    loc=record['locator']
    if not isinstance(loc,dict) or set(loc) not in ({'path'},{'https_url'}): raise ValueError('Invalid media locator')
    return record


class PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to a checked public IP while validating TLS for the original host."""
    def __init__(self, host, ip):
        super().__init__(host, timeout=10, context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        sock=socket.create_connection((self.ip,443),self.timeout)
        try: self.sock=self._context.wrap_socket(sock,server_hostname=self.host)
        except BaseException:
            sock.close(); raise


@contextmanager
def open_locator(locator):
    if 'path' in locator:
        p=Path(locator['path'])
        if not p.is_absolute() or not p.is_file() or p.is_symlink() or p.is_junction():
            raise PermissionError('Approved local media must be a regular absolute file')
        with p.open('rb') as f: yield f
        return
    u=urlsplit(locator['https_url'])
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443) or u.fragment or not u.path or any(c.isspace() or ord(c)<32 for c in locator['https_url']):
        raise ValueError('Only approved direct HTTPS media URLs are supported')
    # No redirects, proxies, credentials, or DNS rebinding to local services.
    ips=sorted({x[4][0] for x in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)})
    if not ips or any(not ipaddress.ip_address(x).is_global or ipaddress.ip_address(x).is_multicast for x in ips):
        raise PermissionError('Media must resolve exclusively to public unicast addresses')
    conn=PinnedHTTPS(u.hostname,ips[0])
    try:
        conn.request('GET',u.path+('?' + u.query if u.query else ''),headers={'Accept':'audio/wav,application/octet-stream','User-Agent':'Gobshite-approved-media/0.1'})
        r=conn.getresponse()
        if r.status!=200: raise RuntimeError('Approved media download unavailable')
        if r.getheader('Content-Encoding','identity')!='identity': raise ValueError('Compressed transfer is not supported')
        yield r
    finally: conn.close()


def verify_wav(path):
    with wave.open(str(path),'rb') as f:
        rate=f.getframerate(); frames=f.getnframes(); channels=f.getnchannels()
        if f.getcomptype()!='NONE' or f.getsampwidth()!=2 or channels not in (1,2) or not 8000<=rate<=96000 or not frames or frames/rate>86400:
            raise ValueError('Only bounded mono/stereo PCM16 WAV supported')
        count=0
        while True:
            raw=f.readframes(65536)
            if not raw: break
            count+=len(raw)
        if count!=frames*channels*2: raise ValueError('Incomplete WAV data')
    return {'sample_rate':rate,'frames':frames,'channels':channels}


def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()


class MediaStore:
    def __init__(self,intake):
        self.intake=intake; self.r=intake.r; self.root=self.r.path.parent/'approved-media'
        self.root.mkdir(mode=0o700,exist_ok=True)
        if self.root.is_symlink() or self.root.is_junction(): raise PermissionError('Media store cannot be a link')
        with self.r.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS geezer_media(id TEXT PRIMARY KEY,item_id TEXT NOT NULL,grant_id TEXT NOT NULL,
                       sha256 TEXT NOT NULL,record TEXT NOT NULL,created TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0)''')

    def allowed(self, db, item_id, grant_id):
        item=self.intake._item(db,item_id)
        if not item['enabled']: raise PermissionError('Watch disabled')
        self.r._grant(db,grant_id,item['speaker'],item_id)
        return item

    def acquire(self, values, *, lookup=inventory, opener=open_locator):
        p=acquire_params(values); item_id,grant=p['item_id'],p['grant_id']
        with closing(self.r.connect()) as db: self.allowed(db,item_id,grant)
        rec=lookup(p['asset_key'])
        if rec['item_id']!=item_id: raise PermissionError('Approved asset publication mismatch')
        ident='media-'+hashlib.sha256(canonical([item_id,grant,rec['sha256']]).encode()).hexdigest()
        dest=self.root/(ident+'.wav')
        with closing(self.r.connect()) as db:
            old=db.execute('SELECT * FROM geezer_media WHERE id=?',(ident,)).fetchone()
            if old:
                if old['deleted']: raise PermissionError('Media asset was erased')
                if not dest.is_file() or dest.is_symlink() or file_hash(dest)!=rec['sha256']:
                    raise ValueError('Existing approved media integrity mismatch')
                return self.public(old)
        h=hashlib.sha256(); count=0; deadline=time.monotonic()+120
        with tempfile.TemporaryDirectory(prefix='acquire-',dir=self.root) as tmp:
            target=Path(tmp)/'media.wav'
            with opener(rec['locator']) as src,target.open('xb') as out:
                while True:
                    if time.monotonic()>deadline: raise TimeoutError('Media acquisition deadline')
                    buf=(src.read1 if hasattr(src,'read1') else src.read)(65536)
                    if not buf: break
                    count+=len(buf)
                    if count>rec['bytes']: raise ValueError('Media exceeded approved size')
                    h.update(buf); out.write(buf)
            if count!=rec['bytes'] or h.hexdigest()!=rec['sha256']: raise ValueError('Approved media hash/size mismatch')
            evidence=verify_wav(target)
            evidence.update(bytes=count,access_evidence=rec['access_evidence'])
            with self.r.transaction() as db:
                self.allowed(db,item_id,grant)
                if dest.exists():
                    # A crash may leave an orphaned, content-verified file; reuse only exact bytes.
                    if not dest.is_file() or dest.is_symlink() or file_hash(dest)!=rec['sha256']: raise FileExistsError('Media collision')
                else:
                    os.replace(target,dest)
                db.execute('INSERT INTO geezer_media(id,item_id,grant_id,sha256,record,created) VALUES (?,?,?,?,?,?)',
                           (ident,item_id,grant,rec['sha256'],canonical(evidence),now()))
                return self.public(db.execute('SELECT * FROM geezer_media WHERE id=?',(ident,)).fetchone())

    @staticmethod
    def public(row):
        return {**{k:row[k] for k in ('id','item_id','grant_id','sha256','created')},**json.loads(row['record']),'deleted':bool(row['deleted'])}

    def list(self,item_id=None):
        with closing(self.r.connect()) as db:
            return [self.public(r) for r in db.execute('SELECT * FROM geezer_media WHERE (? IS NULL OR item_id=?) ORDER BY created LIMIT 1000',(item_id,item_id))]

    def delete(self,ident):
        key(ident)
        with self.r.transaction() as db:
            row=db.execute('SELECT * FROM geezer_media WHERE id=?',(ident,)).fetchone()
            if not row: raise FileNotFoundError('Unknown media asset')
            (self.root/(ident+'.wav')).unlink(missing_ok=True)
            db.execute('UPDATE geezer_media SET deleted=1 WHERE id=?',(ident,))
        return {'id':ident,'status':'deleted'}

    def transcribe_turns(self,values,*, recognizer=None,clip_library=None):
        from .geezer_transcribe import transcribe
        p=turn_params(self.intake.root,values); ident=p.pop('asset_id'); turns=p.pop('turns')
        with closing(self.r.connect()) as db:
            row=db.execute('SELECT * FROM geezer_media WHERE id=? AND deleted=0',(ident,)).fetchone()
            if not row: raise FileNotFoundError('Unknown active media asset')
            self.allowed(db,row['item_id'],row['grant_id'])
            asset=self.public(row)
        path=self.root/(ident+'.wav')
        if path.is_symlink() or not path.is_file() or file_hash(path)!=asset['sha256']: raise ValueError('Media integrity mismatch')
        plans=[]
        for t in turns:
            if t['end_ms']*asset['sample_rate']//1000>asset['frames']: raise ValueError('Turn outside approved source')
            segment_id='turn-'+hashlib.sha256(canonical([asset['sha256'],t['start_ms'],t['end_ms']]).encode()).hexdigest()
            args={**p,**t,'item_id':asset['item_id'],'grant_id':asset['grant_id'],'segment_id':segment_id,'audio':'unused.wav'}
            self.intake.prepare_segment(asset['item_id'],**{k:v for k,v in args.items() if k not in ('item_id','audio','asr_model','device','vad_mode','start_ms','end_ms','clip_grant_id')})
            plans.append(args)
        results=[]
        for args in plans:
            try:
                s=transcribe(self.intake,args,recognizer=recognizer,approved_asset=(path,asset),clip_library=clip_library)
                results.append({'segment_id':args['segment_id'],'sample_id':s['id'],'status':s['status'],**{k:s[k] for k in ('clip_status','clip_ids','clip_reason','acoustic_status','acoustic_candidates','acoustic_reason') if k in s}})
            except (ValueError,PermissionError,FileNotFoundError,FileExistsError,RuntimeError) as exc:
                results.append({'segment_id':args['segment_id'],'status':'blocked','reason':type(exc).__name__})
        return {'asset_id':ident,'results':results,'accepted':sum(x['status']!='blocked' for x in results)}
