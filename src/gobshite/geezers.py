"""Opt-in dialect contributor registry; nominations are never training permission."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from importlib.resources import files
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from .dataset import source_id, write_jsonl
from .style import DIALECTS, ERAS, REGISTERS, Style
from .validate import validate

RIGHTS = ('consented', 'licensed-for-training', 'public-domain', 'documented-exception')
KINDS = ('conversation', 'interview', 'performance', 'literary', 'reconstruction', 'social-post')
CHECKS = frozenset(('attribution', 'dialect', 'context', 'rights', 'privacy'))


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def text(value, label, limit=2048, *, preserve=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\0' in value:
        raise ValueError(f'Invalid {label}')
    return value if preserve else value.strip()


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}', value):
        raise ValueError('Invalid identifier')
    return value


def check_dialects(values):
    if not isinstance(values, list) or not values or any(v not in DIALECTS for v in values) or len(set(values)) != len(values):
        raise ValueError('Select distinct supported dialects')
    return values


def nominations():
    rows = json.loads(files('gobshite.data').joinpath('geezer-nominations.json').read_text(encoding='utf-8'))
    return rows


def expires(value):
    if value is None:
        return None
    dt = datetime.fromisoformat(text(value, 'expiry', 80))
    if dt.tzinfo is None or dt <= datetime.now(timezone.utc):
        raise ValueError('Expiry must be a future offset-aware date')
    return dt.astimezone(timezone.utc).isoformat()


class Registry:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_symlink() or self.path.is_junction():
            raise ValueError('Registry cannot be a link')
        self.bundled = {r['id']: r for r in nominations()}
        with closing(self.connect()) as db, db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS nominees (id TEXT PRIMARY KEY, record TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS certifications (
                id TEXT PRIMARY KEY, speaker TEXT NOT NULL, dialect TEXT NOT NULL,
                reviewer TEXT NOT NULL, evidence TEXT NOT NULL, created TEXT NOT NULL,
                withdrawn TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS active_cert ON certifications(speaker,dialect) WHERE withdrawn IS NULL;
            CREATE TABLE IF NOT EXISTS grants (
                id TEXT PRIMARY KEY, speaker TEXT NOT NULL, source_key TEXT NOT NULL,
                rights TEXT NOT NULL, evidence TEXT NOT NULL, reviewer TEXT NOT NULL,
                expires TEXT, created TEXT NOT NULL, revoked TEXT);
            CREATE TABLE IF NOT EXISTS samples (
                id TEXT PRIMARY KEY, speaker TEXT NOT NULL, source_key TEXT NOT NULL,
                segment TEXT NOT NULL, dialect TEXT NOT NULL, cert TEXT NOT NULL REFERENCES certifications(id),
                grant_id TEXT NOT NULL REFERENCES grants(id), fingerprint TEXT NOT NULL,
                record TEXT, created TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending', decision TEXT,
                UNIQUE(speaker,source_key,segment));
            ''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA secure_delete=ON')
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def _nominee(self, db, speaker):
        key(speaker)
        if speaker in self.bundled:
            return self.bundled[speaker]
        row = db.execute('SELECT record FROM nominees WHERE id=?', (speaker,)).fetchone()
        if not row:
            raise FileNotFoundError('Unknown nominee')
        return json.loads(row['record'])

    def list(self, dialect=None):
        if dialect is not None and dialect not in DIALECTS:
            raise ValueError('Unknown dialect')
        with closing(self.connect()) as db:
            rows = list(self.bundled.values()) + [json.loads(r[0]) for r in db.execute('SELECT record FROM nominees ORDER BY id')]
            certs = {(r['speaker'], r['dialect']): r['id'] for r in db.execute('SELECT * FROM certifications WHERE withdrawn IS NULL')}
            grants = {r[0] for r in db.execute('SELECT DISTINCT speaker FROM grants WHERE revoked IS NULL AND (expires IS NULL OR expires>?)', (now(),))}
        result = []
        for r in rows:
            if dialect is not None and dialect not in r['dialects']:
                continue
            certified = [d for d in r['dialects'] if (r['id'],d) in certs]
            active = r['id'] in grants
            result.append({**r, 'status': ('contributing' if active else 'certified') if certified else 'nominated',
                           'certified_dialects': certified, 'active_grant': active})
        return result

    def nominate(self, *, id, name, dialects, note):
        key(id)
        row = {'id': id, 'name': text(name, 'display name', 160),
               'dialects': check_dialects(dialects), 'note': text(note, 'nomination note'),
               'kind': 'contributor', 'evidence': 'operator-nomination', 'references': [],
               'status': 'nominated', 'training_rights': 'unverified'}
        with self.transaction() as db:
            if id in self.bundled or db.execute('SELECT 1 FROM nominees WHERE id=?', (id,)).fetchone():
                raise FileExistsError('Nominee already exists')
            db.execute('INSERT INTO nominees VALUES (?,?)', (id,canonical(row)))
        return row

    def certify(self, speaker, *, dialect, reviewer, evidence):
        with self.transaction() as db:
            nominee = self._nominee(db, speaker)
            if dialect not in nominee['dialects']:
                raise ValueError('Dialect not nominated for speaker')
            if speaker.startswith('bbc-voices-') or speaker == 'ivie-cardiff-speakers':
                raise ValueError('Nominate a specific archive speaker, not an entire collection')
            if db.execute('SELECT 1 FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL', (speaker,dialect)).fetchone():
                raise FileExistsError('Already certified; withdraw before recertifying')
            record = (uuid4().hex,speaker,dialect,text(reviewer,'reviewer',160),text(evidence,'linguistic evidence',8192),now())
            db.execute('INSERT INTO certifications(id,speaker,dialect,reviewer,evidence,created) VALUES (?,?,?,?,?,?)',record)
        return {'id': record[0], 'speaker': speaker, 'dialect': dialect, 'status': 'certified'}

    def withdraw(self, cert):
        key(cert)
        with self.transaction() as db:
            if not db.execute('UPDATE certifications SET withdrawn=COALESCE(withdrawn,?) WHERE id=?',(now(),cert)).rowcount:
                raise FileNotFoundError('Unknown certification')
        return {'id':cert,'status':'withdrawn'}

    def certifications(self, speaker=None):
        with closing(self.connect()) as db:
            if speaker is not None:
                self._nominee(db,speaker)
            return [dict(r) for r in db.execute('SELECT * FROM certifications WHERE (? IS NULL OR speaker=?) ORDER BY created LIMIT 1000',(speaker,speaker))]

    def grant(self, *, speaker, source_key, rights, evidence, reviewer, allow_training, expires_at=None):
        if allow_training is not True or rights not in RIGHTS:
            raise PermissionError('A documented training rights basis is required')
        with self.transaction() as db:
            self._nominee(db,speaker)
            record = (uuid4().hex,speaker,key(source_key),rights,text(evidence,'rights evidence',8192),
                      text(reviewer,'reviewer',160),expires(expires_at),now())
            db.execute('INSERT INTO grants(id,speaker,source_key,rights,evidence,reviewer,expires,created) VALUES (?,?,?,?,?,?,?,?)',record)
        return {'id':record[0],'speaker':speaker,'source_key':source_key,'rights':rights,'expires':record[6]}

    def grants(self, speaker=None):
        with closing(self.connect()) as db:
            if speaker is not None:
                self._nominee(db,speaker)
            return [dict(r) for r in db.execute('SELECT * FROM grants WHERE (? IS NULL OR speaker=?) ORDER BY created LIMIT 1000',(speaker,speaker))]

    def revoke(self, grant):
        key(grant)
        with self.transaction() as db:
            if not db.execute('UPDATE grants SET revoked=COALESCE(revoked,?) WHERE id=?',(now(),grant)).rowcount:
                raise FileNotFoundError('Unknown grant')
        return {'id':grant,'status':'revoked'}

    @staticmethod
    def _grant(db, grant_id, speaker, source_key):
        row = db.execute('SELECT * FROM grants WHERE id=? AND speaker=? AND source_key=? AND revoked IS NULL AND (expires IS NULL OR expires>?)',
                         (grant_id,speaker,source_key,now())).fetchone()
        if not row:
            raise PermissionError('No active matching source permission')
        return row

    @staticmethod
    def _eligible(db, row):
        Registry._grant(db,row['grant_id'],row['speaker'],row['source_key'])
        if not db.execute('SELECT 1 FROM certifications WHERE id=? AND speaker=? AND dialect=? AND withdrawn IS NULL',
                          (row['cert'],row['speaker'],row['dialect'])).fetchone():
            raise PermissionError('Certification inactive')

    def ingest(self, *, speaker, dialect, grant_id, source_key, segment_id, transcript, era, register,
               material_kind, context, year=None, audio_analysis=None):
        if dialect not in DIALECTS or era not in ERAS or register not in REGISTERS or material_kind not in KINDS:
            raise ValueError('Unknown dialect, era, register or material kind')
        Style(era=era,year=year,dialect=dialect,register=register)
        record = {'transcript':text(transcript,'transcript',16000,preserve=True),'era':era,'register':register,
                  'material_kind':material_kind,'context':text(context,'source context',2048),'year':year}
        if audio_analysis is not None:
            if not isinstance(audio_analysis,dict) or audio_analysis.get('schema')!='gobshite.stemlab-speech.v1' or len(canonical(audio_analysis))>512*1024:
                raise ValueError('Invalid bounded StemLab evidence')
            record['audio_analysis']=audio_analysis
        fingerprint = hashlib.sha256(canonical([speaker,dialect,grant_id,source_key,segment_id,record]).encode()).hexdigest()
        with self.transaction() as db:
            self._nominee(db,speaker)
            self._grant(db,key(grant_id),speaker,key(source_key))
            cert = db.execute('SELECT id FROM certifications WHERE speaker=? AND dialect=? AND withdrawn IS NULL',(speaker,dialect)).fetchone()
            if not cert:
                raise PermissionError('Speaker not certified for this dialect')
            old = db.execute('SELECT * FROM samples WHERE speaker=? AND source_key=? AND segment=?',(speaker,source_key,key(segment_id))).fetchone()
            if old:
                if old['status']=='deleted' or old['fingerprint']!=fingerprint or old['cert']!=cert[0]:
                    raise FileExistsError('Segment identity already used; no overwrite')
                return self._sample(old,False)
            sample_id = uuid4().hex
            db.execute('INSERT INTO samples(id,speaker,source_key,segment,dialect,cert,grant_id,fingerprint,record,created) VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (sample_id,speaker,source_key,segment_id,dialect,cert[0],grant_id,fingerprint,canonical(record),now()))
            return self._sample(self._get(db,sample_id),False)

    @staticmethod
    def _get(db, sample):
        row = db.execute('SELECT rowid,* FROM samples WHERE id=?',(key(sample),)).fetchone()
        if not row:
            raise FileNotFoundError('Unknown sample')
        return row

    @staticmethod
    def _sample(row, include_text):
        result = {k:row[k] for k in ('id','speaker','source_key','segment','dialect','cert','grant_id','created','revision','status')}
        if include_text and row['record'] is not None:
            result.update(record=json.loads(row['record']),decision=json.loads(row['decision']) if row['decision'] else None)
        return result

    def sample(self, sample):
        with closing(self.connect()) as db:
            return self._sample(self._get(db,sample),True)

    def samples(self, *, speaker=None, dialect=None, status=None, after=0, limit=100):
        if dialect is not None and dialect not in DIALECTS or status is not None and status not in ('pending','approved','rejected','deleted'):
            raise ValueError('Invalid filter')
        if type(after) is not int or not 0<=after<2**63 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('Invalid pagination')
        with closing(self.connect()) as db:
            rows=db.execute('''SELECT rowid,* FROM samples WHERE rowid>? AND (? IS NULL OR speaker=?)
              AND (? IS NULL OR dialect=?) AND (? IS NULL OR status=?) ORDER BY rowid LIMIT ?''',
              (after,speaker,speaker,dialect,dialect,status,status,limit+1)).fetchall()
        return {'samples':[self._sample(r,False) for r in rows[:limit]],'next_after':rows[limit-1]['rowid'] if len(rows)>limit else None}

    def review(self, sample, *, status, reviewer, expected_revision, checks, note, neutral_source=None,
               neutral_rights=None, neutral_evidence=None, style=None):
        if status not in ('approved','rejected') or type(expected_revision) is not int or not isinstance(checks,list) or set(checks)-CHECKS:
            raise ValueError('Invalid review')
        decision={'reviewer':text(reviewer,'reviewer',160),'checks':sorted(set(checks)),'note':text(note,'review note',4096),'reviewed_at':now()}
        with self.transaction() as db:
            row=self._get(db,sample)
            if row['revision']!=expected_revision or row['status']=='deleted':
                raise FileExistsError('Sample changed; refresh before reviewing')
            if status=='approved':
                self._eligible(db,row)
                if set(checks)!=CHECKS:
                    raise ValueError('All review checks required')
            if any(x is not None for x in (neutral_source,neutral_rights,neutral_evidence,style)):
                if status!='approved' or neutral_rights not in ('original','public-domain','licensed-for-training') or not isinstance(style,dict):
                    raise ValueError('A reviewed pair requires approved speech and explicit neutral source rights and style')
                # Require the reviewer to score every control, not inherit comedic defaults.
                from .style import TECHNIQUES
                if not set(TECHNIQUES)<=set(style) or not {'dialect','era','register'}<=set(style):
                    raise ValueError('Explicitly label all style controls and the dialect, era and register')
                spec=Style.from_dict(style)
                rec=json.loads(row['record'])
                if (spec.dialect,spec.era,spec.register,spec.year)!=(row['dialect'],rec['era'],rec['register'],rec['year']) or spec.authenticity=='fusion':
                    raise ValueError('Pair style must match observed speech metadata')
                neutral=text(neutral_source,'neutral equivalent',16000,preserve=True)
                verdict=validate(neutral,rec['transcript'],spec)
                if not verdict.passed or 'unchanged_output' in verdict.warnings:
                    raise ValueError('Pair fails structural validation')
                decision.update(neutral_source=neutral,neutral_rights=neutral_rights,
                                neutral_evidence=text(neutral_evidence,'neutral source rights evidence',4096),style=spec.to_dict())
            db.execute('UPDATE samples SET status=?,revision=revision+1,decision=? WHERE id=?',(status,canonical(decision),sample))
            return self._sample(self._get(db,sample),False)

    def delete(self, sample):
        with self.transaction() as db:
            self._get(db,sample)
            db.execute("UPDATE samples SET status='deleted',record=NULL,decision=NULL,revision=revision+1 WHERE id=? AND status!='deleted'",(sample,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='geezer_pair_proposals'").fetchone():
                db.execute('DELETE FROM geezer_pair_proposals WHERE sample_id=?',(sample,))
        return {'id':sample,'status':'deleted'}

    def _export_row(self, db, row, kind):
        if row['status'] != 'approved':
            return None
        try:
            self._eligible(db,row)
            grant=self._grant(db,row['grant_id'],row['speaker'],row['source_key'])
        except PermissionError:
            return None
        record=json.loads(row['record']); decision=json.loads(row['decision'])
        prov={'origin':'certified-geezer','rights':'public-domain' if grant['rights']=='public-domain' else 'licensed-for-training',
              'speaker_id':row['speaker'],'sample_id':row['id'],'sample_revision':row['revision'],
              'grant_id':row['grant_id'],'certification_id':row['cert'],'source_key':row['source_key'],
              'source_family':'geezer:'+row['speaker']}
        if row['source_key'].startswith(('social-','regional-')):
            prov['source_context']=record['context']
        if grant['rights']=='documented-exception':
            # A research exception is not a licence or permission to redistribute.
            # Keep these rows out of the ordinary paired/approved training pipeline.
            if kind!='speech':
                return None
            prov['rights']='documented-exception'
        if kind=='speech':
            return {'dialect':row['dialect'],'era':record['era'],'year':record['year'],'register':record['register'],
                    'material_kind':record['material_kind'],'text':record['transcript'],'provenance':prov}
        if 'neutral_source' in decision:
            source=decision['neutral_source']
            prov['source_provenance']={'rights':decision['neutral_rights'],'source_family':'geezer:'+row['speaker']}
            return {'source_id':source_id(source),'source':source,'output':record['transcript'],'style':decision['style'],
                    'review':'pending','provenance':prov}
        return None

    def export(self, path, *, kind, dialect=None):
        if kind not in ('speech','pairs') or dialect is not None and dialect not in DIALECTS:
            raise ValueError('Unknown export type or dialect')
        with self.transaction() as db:
            count=0
            def rows():
                nonlocal count
                for row in db.execute("SELECT * FROM samples WHERE status='approved' AND (? IS NULL OR dialect=?) ORDER BY id",(dialect,dialect)):
                    item=self._export_row(db,row,kind)
                    if item is not None:
                        count+=1
                        yield item
            write_jsonl(path,rows())
        return {'kind':kind,'count':count,'snapshot':True}

    def audit(self, path, *, kind):
        """Check an unmodified registry export against current decisions and grants."""
        if kind not in ('speech','pairs'):
            raise ValueError('Unknown export type')
        total=invalid=0
        invalid_lines=[]
        with self.transaction() as db, Path(path).open('r',encoding='utf-8') as stream:
            while line := stream.readline(512*1024):
                if len(line)>=512*1024:
                    raise ValueError('Oversized snapshot row')
                total+=1
                try:
                    item=json.loads(line)
                    original=self._get(db,item['provenance']['sample_id'])
                    expected=self._export_row(db,original,kind)
                    valid=expected is not None and canonical(expected)==canonical(item)
                except (ValueError,TypeError,KeyError,FileNotFoundError):
                    valid=False
                if not valid:
                    invalid+=1
                    if len(invalid_lines)<100:
                        invalid_lines.append(total)
        return {'kind':kind,'rows':total,'invalid':invalid,'invalid_lines':invalid_lines,'valid':invalid==0}
