"""Private, retention-only audio evidence from attributed, permitted PCM WAVs.

StemLab supplies word timestamps. Duration heuristics are suggestions, not
claims about stress, pronunciation, emotion, identity or dialect authenticity.
Nothing in this library is exported to either text or audio model training.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import tempfile
import wave
from uuid import uuid4

from .daemon_ops import workspace_path
from .geezer_media import MAX_BYTES, file_hash, verify_wav
from .geezers import canonical, expires, key, now, text
from .lexicon import load_pack
from .style import DIALECTS
from .vocal_flourishes import LABELS as ACOUSTIC_LABELS

MAX_SECONDS = 12
MAX_AUTO = 8
MAX_CLIPS = 2000
MAX_LIBRARY_BYTES = 512 * 1024 * 1024
RIGHTS = {'consented', 'licensed-for-retention', 'public-domain', 'documented-exception'}
LABELS = {'colloquialism', 'pronunciation', 'comic-timing', 'rhythm', 'emphasis',
          'laughter', 'intonation', 'vocal-flourish', 'pause-candidate',
          'lengthening-candidate', 'repetition-candidate'} | ACOUSTIC_LABELS
BAD_FLAGS = {'decoder-repetition', 'language-mismatch', 'timestamp-beyond-crop'}
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


def checksum(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('Expected SHA-256 digest')
    return value


def tokens(value):
    return WORD.findall(value.casefold().replace('’', "'"))


def duration_bounds(first, last, *, maximum=86400000):
    if type(first) is not int or type(last) is not int or not 0 <= first < last <= maximum:
        raise ValueError('Invalid source-clock range')
    return first, last


def capture_params(root, values):
    required = {'grant_id', 'audio', 'start_ms', 'end_ms', 'label', 'note'}
    if not required <= set(values) or set(values) - required - {'sample_id'}:
        raise ValueError('Expected retention grant, local WAV and explicitly selected clip range')
    p = dict(values)
    key(p['grant_id']); workspace_path(root, p['audio'])
    first, last = duration_bounds(p['start_ms'], p['end_ms'])
    if last - first > MAX_SECONDS * 1000:
        raise ValueError('Clip exceeds 12 seconds')
    if p['label'] not in LABELS:
        raise ValueError('Unknown evidence label')
    text(p['note'], 'clip note', 500)
    if p.get('sample_id') is not None:
        key(p['sample_id'])
    return p


def acoustic_params(root, values):
    required = {'grant_id','audio','start_ms','end_ms'}
    if not required <= set(values) or set(values)-required-{'sample_id'}:
        raise ValueError('Expected retention grant, local WAV and attributed analysis range')
    p=dict(values);key(p['grant_id']);workspace_path(root,p['audio'])
    a,b=duration_bounds(p['start_ms'],p['end_ms'])
    if b-a>120000:
        raise ValueError('Acoustic analysis range exceeds 120 seconds')
    if p.get('sample_id') is not None:key(p['sample_id'])
    return p


def suggest(evidence, dialect, *, pack=None):
    """Suggest bounded clips, with absolute source-frame intervals.

    Lexicon matching uses only complete consecutive timed words. Timing
    outliers and repetition are review leads, not acoustic classifications.
    """
    if evidence.get('schema') != 'gobshite.stemlab-speech.v1' or BAD_FLAGS & set(evidence.get('flags', [])):
        return []
    rate, lower, upper = (evidence[k] for k in ('source_sample_rate', 'source_start_frame', 'source_end_frame'))
    if type(rate) is not int or not 8000 <= rate <= 96000 or not 0 <= lower < upper:
        raise ValueError('Invalid StemLab source clock')
    terms = {}
    for entry in (pack or load_pack())['entries']:
        if dialect not in entry['dialects'] and 'general-british' not in entry['dialects']:
            continue
        if entry['status'] == 'invented':
            continue
        for expression in [entry['expression'], *entry.get('variants', [])]:
            phrase = tuple(tokens(expression))
            if phrase and len(phrase) <= 12:
                # Keep explicitly dialect-associated entries before general ones.
                specific = dialect in entry['dialects']
                old = terms.get(phrase)
                if old is None or specific and not old[0]:
                    terms[phrase] = (specific, entry['expression'], entry['status'])
    words = []
    for i, segment in enumerate(evidence['segments']):
        for w in segment['words']:
            a,b,p = w['start_seconds'],w['end_seconds'],w['probability']
            if not all(type(v) in (float,int) and math.isfinite(v) for v in (a,b,p)) or not 0 <= p <= 1:
                raise ValueError('Invalid word timing')
            first,last=round(a*rate),round(b*rate)
            if not lower <= first < last <= upper:
                continue
            # A low-confidence or multi-token ASR item breaks lexical matching.
            ts=tokens(w['word'])
            words.append({'word':ts[0] if len(ts)==1 and p>=.65 else None,
                          'start':first,'end':last,'prob':p,'segment':i})
    candidates=[]
    def add(chunk, label, note, priority, *, start=None, end=None):
        if any(w['word'] is None for w in chunk):
            return
        first=max(lower, (chunk[0]['start'] if start is None else start)-rate//5)
        last=min(upper, (chunk[-1]['end'] if end is None else end)+rate//5)
        if 0 < last-first <= MAX_SECONDS*rate:
            candidates.append({'start_frame':first,'end_frame':last,'label':label,'note':note,
                               'min_word_probability':round(min(w['prob'] for w in chunk),4),
                               'priority':priority})
    for i,w in enumerate(words):
        if w['word'] is None:
            continue
        for size in range(1,min(12,len(words)-i)+1):
            chunk=words[i:i+size]
            if chunk[-1]['segment']!=w['segment'] or any(b['start']-a['end']>rate//2 or b['start']<a['start'] for a,b in zip(chunk,chunk[1:])):
                break
            match=terms.get(tuple(x['word'] for x in chunk))
            if match:
                specific,expression,status=match
                add(chunk,'colloquialism',f'Lexicon match: {expression}; {status}; '+('target-associated' if specific else 'shared British lead'), 4 if specific else 3)
        if i+1<len(words):
            nxt=words[i+1]; gap=nxt['start']-w['end']
            if nxt['word'] and 0 <= gap <= rate//2 and nxt['word']==w['word']:
                add([w,nxt],'repetition-candidate','Consecutive repeated timed word; listen for delivery',2)
            if nxt['word'] and rate*.45 <= gap <= rate*2:
                add([w,nxt],'pause-candidate',f'Between-word gap {gap/rate:.2f}s; listen for timing',1)
    durations=[(w['end']-w['start'])/max(1,len(w['word'])) for w in words if w['word']]
    if len(durations)>=6:
        typical=median(durations)
        for w in words:
            if w['word'] and w['end']-w['start']>=rate*.55 and (w['end']-w['start'])/len(w['word'])>=2.5*typical:
                add([w],'lengthening-candidate','Word duration outlier relative to this segment; listen for actual emphasis',2)
    # Retain the best non-overlapping passages, not a clip per matched token.
    chosen=[]
    for c in sorted(candidates,key=lambda x:(-x['priority'],-x['min_word_probability'],x['start_frame'],x['end_frame'])):
        if any(c['start_frame']<p['end_frame'] and p['start_frame']<c['end_frame'] for p in chosen):
            continue
        chosen.append({k:v for k,v in c.items() if k!='priority'})
        if len(chosen)==MAX_AUTO:
            break
    return sorted(chosen,key=lambda x:x['start_frame'])


class ClipLibrary:
    def __init__(self, registry, workspace):
        self.r,self.workspace=registry,workspace
        self.root=registry.path.parent/'audio-clips'
        self.root.mkdir(mode=0o700,exist_ok=True)
        if self.root.is_symlink() or self.root.is_junction():
            raise ValueError('Clip library must not be a link')
        with self.r.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS clip_grants (
                    id TEXT PRIMARY KEY,speaker TEXT NOT NULL,dialect TEXT NOT NULL,
                    cert TEXT NOT NULL,source_key TEXT NOT NULL,sha256 TEXT NOT NULL,
                    start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,record TEXT NOT NULL,
                    expires TEXT,revoked TEXT,created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audio_clips (
                    id TEXT PRIMARY KEY,grant_id TEXT NOT NULL REFERENCES clip_grants(id),
                    sample_id TEXT,record TEXT,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',revision INTEGER NOT NULL DEFAULT 0,
                    review TEXT,created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS clip_settings (id INTEGER PRIMARY KEY CHECK(id=1),auto_acoustic INTEGER NOT NULL CHECK(auto_acoustic IN (0,1)));
                INSERT OR IGNORE INTO clip_settings VALUES (1,0);
            ''')

    def settings(self):
        with closing(self.r.connect()) as db:
            enabled=db.execute('SELECT auto_acoustic FROM clip_settings WHERE id=1').fetchone()[0]
        return {'auto_acoustic':bool(enabled),'model':'swift_f0','device':'cpu','requires_audio_retention':True}

    def configure(self, *, auto_acoustic):
        if type(auto_acoustic) is not bool:
            raise ValueError('Expected explicit boolean auto_acoustic')
        with self.r.transaction() as db:
            db.execute('UPDATE clip_settings SET auto_acoustic=? WHERE id=1',(int(auto_acoustic),))
        return self.settings()

    def grant(self, *, speaker, dialect, source_key, sha256, start_ms, end_ms,
              source_reference, rights, evidence, reviewer, attribution_evidence,
              allow_retention, expires_at=None):
        if allow_retention is not True or rights not in RIGHTS:
            raise PermissionError('Explicit audio retention rights required')
        duration_bounds(start_ms,end_ms); checksum(sha256); key(source_key)
        record={'source_reference':text(source_reference,'source reference',2048), 'rights':rights,
                'evidence':text(evidence,'retention rights',8192),'reviewer':text(reviewer,'reviewer',160),
                'attribution_evidence':text(attribution_evidence,'attribution evidence',8192),
                'purpose':'reference-only; not audio training'}
        ident=uuid4().hex
        with self.r.transaction() as db:
            self.r._nominee(db,speaker)
            cert=db.execute('SELECT id FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL',(speaker,dialect)).fetchone()
            if not cert:
                raise PermissionError('Speaker dialect must be reviewed')
            db.execute('INSERT INTO clip_grants VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (ident,speaker,dialect,cert[0],source_key,sha256,start_ms,end_ms,canonical(record),expires(expires_at),None,now()))
            return self._public_grant(db.execute('SELECT * FROM clip_grants WHERE id=?',(ident,)).fetchone())

    @staticmethod
    def _public_grant(row):
        return {**{k:row[k] for k in row.keys() if k!='record'},**json.loads(row['record'])}

    def grants(self, speaker=None):
        with closing(self.r.connect()) as db:
            return [self._public_grant(row) for row in db.execute('SELECT * FROM clip_grants WHERE (? IS NULL OR speaker=?) ORDER BY created LIMIT 1000',(speaker,speaker))]

    def _allowed(self,db,ident,sample_id=None):
        row=db.execute('SELECT * FROM clip_grants WHERE id=? AND revoked IS NULL AND (expires IS NULL OR expires>?)',(key(ident),now())).fetchone()
        if not row or not db.execute('SELECT 1 FROM certifications WHERE id=? AND withdrawn IS NULL',(row['cert'],)).fetchone():
            raise PermissionError('No current audio retention permission')
        if sample_id is not None:
            sample=self.r._get(db,sample_id)
            if sample['status']=='deleted' or any(sample[k]!=row[k] for k in ('speaker','dialect','source_key','cert')):
                raise PermissionError('Clip and sample attribution mismatch')
            self.r._eligible(db,sample)
            evidence=json.loads(sample['record']).get('audio_analysis',{})
            if evidence.get('source_asset_sha256')!=row['sha256']:
                raise PermissionError('Sample lacks matching source-audio digest')
        return row

    def _path(self, ident):
        return self.root/(checksum(ident)+'.wav')

    def _public(self,row):
        result={k:row[k] for k in ('id','grant_id','sample_id','sha256','bytes','status','revision','created')}
        if row['record']:
            result.update(json.loads(row['record']))
        if row['review']:
            result['review']=json.loads(row['review'])
        return result

    def _get(self, db, ident):
        row=db.execute('SELECT * FROM audio_clips WHERE id=?',(checksum(ident),)).fetchone()
        if not row:
            raise FileNotFoundError('Unknown clip')
        return row

    def _store(self, source, grant_id, candidates, *, sample_id=None, expected_sha=None, automatic=False):
        with closing(self.r.connect()) as db:
            grant=dict(self._allowed(db,grant_id,sample_id))
            sample_evidence=json.loads(self.r._get(db,sample_id)['record']).get('audio_analysis',{}) if sample_id else None
        if expected_sha is not None and expected_sha!=grant['sha256']:
            raise PermissionError('Clip permission does not match source hash')
        if not source.is_file() or source.is_symlink() or source.is_junction() or source.stat().st_size>MAX_BYTES or file_hash(source)!=grant['sha256']:
            raise ValueError('Audio does not match approved source digest')
        verify_wav(source)
        with tempfile.TemporaryDirectory(prefix='clip-',dir=self.root) as folder, wave.open(str(source),'rb') as src:
            rate=src.getframerate(); lower=grant['start_ms']*rate//1000; upper=grant['end_ms']*rate//1000
            if upper>src.getnframes():
                raise ValueError('Approved range outside source')
            if sample_evidence:
                if sample_evidence.get('source_sample_rate')!=rate:
                    raise ValueError('Sample clock differs from audio')
                lower=max(lower,sample_evidence['source_start_frame']); upper=min(upper,sample_evidence['source_end_frame'])
            staged=[]
            for raw in candidates:
                c=dict(raw)
                if 'start_ms' in c:
                    c['start_frame']=c.pop('start_ms')*rate//1000; c['end_frame']=c.pop('end_ms')*rate//1000
                first,last=c['start_frame'],c['end_frame']
                if not lower<=first<last<=upper or last-first>MAX_SECONDS*rate:
                    if automatic: continue
                    raise PermissionError('Clip outside permitted speaker range')
                ident=hashlib.sha256(canonical([grant_id,first,last]).encode()).hexdigest()
                dest=Path(folder)/(ident+'.wav'); src.setpos(first); data=src.readframes(last-first)
                if len(data)!=(last-first)*src.getnchannels()*src.getsampwidth():
                    raise ValueError('Incomplete WAV range')
                with wave.open(str(dest),'wb') as out:
                    out.setnchannels(src.getnchannels()); out.setsampwidth(src.getsampwidth()); out.setframerate(rate); out.writeframes(data)
                os.chmod(dest,0o600)
                rec={**c,'speaker':grant['speaker'],'dialect':grant['dialect'],'source_key':grant['source_key'],
                     'source_sha256':grant['sha256'],'source_sample_rate':rate,'automatic_suggestion':automatic,
                     'audio_training':False}
                staged.append((ident,dest,rec,file_hash(dest),dest.stat().st_size))
            if file_hash(source)!=grant['sha256']:
                raise ValueError('Source audio changed during clip extraction')
            results=[]
            with self.r.transaction() as db:
                self._allowed(db,grant_id,sample_id)
                count,total=db.execute("SELECT count(*),COALESCE(sum(bytes),0) FROM audio_clips WHERE status!='deleted'").fetchone()
                for ident,dest,rec,sha,size in staged:
                    old=db.execute('SELECT * FROM audio_clips WHERE id=?',(ident,)).fetchone()
                    if old:
                        # Tombstones prevent silent recapture of deleted/rejected clips.
                        if old['status'] not in ('deleted','rejected'):
                            if old['sample_id']!=sample_id or old['sha256']!=sha:
                                raise FileExistsError('Clip identity already used')
                            # Add new measurements only to unreviewed exact-range clips.
                            # Approved/rejected records are never silently rewritten.
                            if old['status']=='pending' and rec.get('acoustic_observations'):
                                existing=json.loads(old['record']); previous=existing.get('acoustic_observations',[])
                                merged=list(previous)
                                for observation in rec['acoustic_observations']:
                                    if observation not in merged and len(merged)<16: merged.append(observation)
                                if merged!=previous:
                                    existing['acoustic_observations']=merged
                                    db.execute('UPDATE audio_clips SET record=?,revision=revision+1 WHERE id=?',(canonical(existing),ident))
                                    old=self._get(db,ident)
                            results.append(self._public(old))
                        continue
                    if count>=MAX_CLIPS or total+size>MAX_LIBRARY_BYTES:
                        if automatic: break
                        raise OverflowError('Audio library storage cap reached')
                    target=self._path(ident)
                    if target.exists():
                        if target.is_symlink() or target.is_junction() or file_hash(target)!=sha:
                            raise FileExistsError('Clip file collision')
                    else:
                        os.replace(dest,target)
                    db.execute('INSERT INTO audio_clips(id,grant_id,sample_id,record,sha256,bytes,created) VALUES (?,?,?,?,?,?,?)',
                               (ident,grant_id,sample_id,canonical(rec),sha,size,now()))
                    count+=1; total+=size
                    results.append(self._public(self._get(db,ident)))
            return results

    def capture(self, values):
        p=capture_params(self.workspace,values)
        source=workspace_path(self.workspace,p.pop('audio')); grant=p.pop('grant_id'); sample=p.pop('sample_id',None)
        return {'clips':self._store(source,grant,[p],sample_id=sample)}

    def _acoustic(self,source,grant_id,first,last,*,sample_id=None,evidence=None,rate=None):
        """Verify attribution/retention before reading or running any model."""
        from . import vocal_flourishes as vf
        with closing(self.r.connect()) as db:
            grant=dict(self._allowed(db,grant_id,sample_id))
            if sample_id is not None:
                stored=json.loads(self.r._get(db,sample_id)['record']).get('audio_analysis')
                if evidence is not None and stored!=evidence:
                    raise PermissionError('Acoustic evidence differs from stored sample')
                evidence=stored
        if not source.is_file() or source.is_symlink() or source.is_junction() or source.stat().st_size>MAX_BYTES or file_hash(source)!=grant['sha256']:
            raise ValueError('Audio does not match approved source digest')
        verify_wav(source)
        with tempfile.TemporaryDirectory(prefix='flourish-',dir=self.root) as folder, wave.open(str(source),'rb') as src:
            sr=src.getframerate()
            if rate is not None and rate!=sr:raise ValueError('Acoustic source sample rate differs')
            if rate is None: first,last=first*sr//1000,last*sr//1000
            lower,upper=grant['start_ms']*sr//1000,grant['end_ms']*sr//1000
            if evidence is not None:
                if evidence.get('source_sample_rate')!=sr:raise ValueError('Sample clock differs from audio')
                lower=max(lower,evidence['source_start_frame']);upper=min(upper,evidence['source_end_frame'])
            if not lower<=first<last<=min(upper,src.getnframes()) or last-first>vf.MAX_SECONDS*sr:
                raise PermissionError('Acoustic analysis outside permitted speaker range')
            target=Path(folder)/'crop.wav';src.setpos(first);data=src.readframes(last-first)
            if len(data)!=(last-first)*src.getnchannels()*src.getsampwidth():raise ValueError('Incomplete acoustic WAV range')
            with wave.open(str(target),'wb') as out:
                out.setnchannels(src.getnchannels());out.setsampwidth(src.getsampwidth());out.setframerate(sr);out.writeframes(data)
            payload,provenance=vf.local_pitch(target,Path(folder)/'pitch',rate=sr,frames=last-first)
            result=vf.detect(payload,provenance,rate=sr,start_frame=first,end_frame=last,evidence=evidence)
        if file_hash(source)!=grant['sha256']:raise ValueError('Source changed during acoustic analysis')
        with closing(self.r.connect()) as db:self._allowed(db,grant_id,sample_id)
        return result

    def analyse(self, values):
        p=acoustic_params(self.workspace,values)
        source=workspace_path(self.workspace,p['audio']);grant=p['grant_id'];sample=p.get('sample_id')
        report=self._acoustic(source,grant,p['start_ms'],p['end_ms'],sample_id=sample)
        candidates=report.pop('candidates')
        return {**report,'acoustic_candidates':len(candidates),'clips':self._store(source,grant,candidates,sample_id=sample,automatic=True)}

    def auto(self, source, grant, sample_id, evidence, dialect):
        from .vocal_flourishes import combine
        proposals=suggest(evidence,dialect) if evidence else []
        result={'acoustic_status':'disabled','acoustic_candidates':0}
        if self.settings()['auto_acoustic']:
            if evidence is None:
                result['acoustic_status']='no-source-clock'
            else:
                try:
                    report=self._acoustic(source,grant,evidence['source_start_frame'],evidence['source_end_frame'],
                                          rate=evidence['source_sample_rate'],sample_id=sample_id,evidence=evidence)
                    result.update(acoustic_status='analysed',acoustic_candidates=len(report['candidates']))
                    proposals=combine(proposals,report['candidates'])
                except (OSError,ValueError,RuntimeError,ImportError,KeyError) as exc:
                    # ASR succeeded. Do not lose the text or lexical suggestions,
                    # but make the unavailable acoustic analysis visible.
                    result.update(acoustic_status='blocked',acoustic_reason=type(exc).__name__)
        clips=self._store(source,grant,proposals,sample_id=sample_id,expected_sha=evidence['source_asset_sha256'],automatic=True) if proposals else []
        return {**result,'clip_status':'captured' if clips else 'no-eligible-suggestions','clip_ids':[c['id'] for c in clips]}

    def list(self, *, dialect=None, sample_id=None, after=0, limit=100):
        if dialect is not None and dialect not in DIALECTS:
            raise ValueError('Unknown dialect')
        if type(after) is not int or not 0<=after<2**63 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid pagination')
        with closing(self.r.connect()) as db:
            rows=db.execute('''SELECT c.rowid,c.* FROM audio_clips c JOIN clip_grants g ON c.grant_id=g.id
                WHERE c.rowid>? AND (? IS NULL OR g.dialect=?) AND (? IS NULL OR c.sample_id=?)
                ORDER BY c.rowid LIMIT ?''',(after,dialect,dialect,sample_id,sample_id,limit+1)).fetchall()
            result=[]
            for row in rows[:limit]:
                try:
                    self._allowed(db,row['grant_id'],row['sample_id'])
                    result.append(self._public(row))
                except PermissionError:
                    result.append({'id':row['id'],'status':'ineligible'})
            return {'clips':result,'next_after':rows[limit-1]['rowid'] if len(rows)>limit else None}

    def audio(self, ident):
        with self.r.transaction() as db:
            row=self._get(db,ident)
            if row['status'] in ('deleted','rejected'):
                raise FileNotFoundError('Clip unavailable')
            self._allowed(db,row['grant_id'],row['sample_id'])
            path=self._path(ident)
            if path.is_symlink() or path.is_junction() or path.stat().st_size!=row['bytes'] or row['bytes']>MAX_SECONDS*96000*4+4096:
                raise ValueError('Clip integrity mismatch')
            data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=row['sha256']:
                raise ValueError('Clip integrity mismatch')
            return data

    def review(self, ident, *, expected_revision, status, reviewer, note):
        if type(expected_revision) is not int or status not in ('approved','rejected'):
            raise ValueError('Expected exact revision and clip decision')
        record=canonical({'reviewer':text(reviewer,'reviewer',160),'note':text(note,'review note',2048),'reviewed':now()})
        with self.r.transaction() as db:
            row=self._get(db,ident)
            if row['status']=='deleted' or row['revision']!=expected_revision:
                raise FileExistsError('Clip changed; reload')
            self._allowed(db,row['grant_id'],row['sample_id'])
            db.execute('UPDATE audio_clips SET status=?,review=?,revision=revision+1 WHERE id=?',(status,record,ident))
            return self._public(self._get(db,ident))

    def delete(self, ident):
        with self.r.transaction() as db:
            row=self._get(db,ident)
            if row['status']!='deleted':
                self._path(ident).unlink(missing_ok=True)
                db.execute("UPDATE audio_clips SET status='deleted',record=NULL,review=NULL,revision=revision+1 WHERE id=?",(ident,))
        return {'id':ident,'status':'deleted'}

    def revoke(self, ident):
        with self.r.transaction() as db:
            if not db.execute('UPDATE clip_grants SET revoked=COALESCE(revoked,?) WHERE id=?',(now(),key(ident))).rowcount:
                raise FileNotFoundError('Unknown retention grant')
        return {'id':ident,'status':'revoked','purged':self.purge(grant_id=ident)}

    def purge(self, *, grant_id=None):
        # Fail closed on read even if deletion is temporarily blocked by the OS.
        with closing(self.r.connect()) as db:
            rows=db.execute("SELECT * FROM audio_clips WHERE status!='deleted' AND (? IS NULL OR grant_id=?)",(grant_id,grant_id)).fetchall()
            bad=[]
            for row in rows:
                try:
                    self._allowed(db,row['grant_id'],row['sample_id'])
                except PermissionError:
                    bad.append(row['id'])
        count=0
        for ident in bad:
            self.delete(ident); count+=1
        return count
