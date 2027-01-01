"""Private incremental hash cache for advisory exposure audits only.

File identity is a change detector, not cryptographic proof of current bytes.
Default collection and corpus verification never consult this cache.
"""
import hashlib
from pathlib import Path
import re
import time

SCHEMA='gobshite.youtube-efficiency-exposure-cache.v1'
MAX_AGE=7*86400
MAX_ENTRIES=128*180
KEY=re.compile(r'[A-Za-z0-9_-]{11}/analysis-[0-9]{6}/block-[0-9]+\.json')
PIN=re.compile(r'[0-9a-f]{64}')


class BudgetExhausted(Exception):
    pass


def identity(path):
    s=path.stat()
    return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


class Cache:
    def __init__(self,root,previous,*,budget,now=None,hash_file=digest):
        self.root=Path(root)
        self.now=time.time() if now is None else now
        self.budget=budget
        self.hash_file=hash_file
        self.used=self.hits=self.checked=0
        if (not isinstance(previous,dict) or previous.get('schema')!=SCHEMA
                or previous.get('training_authorized') is not False
                or not isinstance(previous.get('entries'),dict)
                or len(previous['entries'])>MAX_ENTRIES):
            raise ValueError('Invalid efficiency cache')
        self.entries=dict(previous['entries'])
        for key,row in self.entries.items():
            if (not KEY.fullmatch(key) or not isinstance(row,dict)
                    or set(row)!={'sha256','identity','checked_epoch'}
                    or not isinstance(row['sha256'],str) or not PIN.fullmatch(row['sha256'])
                    or not isinstance(row['identity'],list) or len(row['identity'])!=5
                    or any(type(v) is not int for v in row['identity'])
                    or type(row['checked_epoch']) not in (int,float)
                    or not 0<=row['checked_epoch']<1e11):
                raise ValueError('Invalid cached hash observation')

    def prune(self,video_ids):
        active=set(video_ids)
        self.entries={k:v for k,v in self.entries.items() if k.split('/',1)[0] in active}

    def verify(self,path,pin):
        path=Path(path)
        key=path.relative_to(self.root).as_posix()
        if not KEY.fullmatch(key) or not isinstance(pin,str) or not PIN.fullmatch(pin):
            raise ValueError('Invalid block hash binding')
        before=identity(path)
        row=self.entries.get(key)
        if (row is not None and row['sha256']==pin and row['identity']==before
                and 0<=self.now-row['checked_epoch']<MAX_AGE):
            self.hits+=1
            return True
        # Never retain a superseded successful observation on failure.
        self.entries.pop(key,None)
        if self.used+before[2]>self.budget:
            raise BudgetExhausted('Incremental hash budget exhausted')
        self.used+=before[2]
        actual=self.hash_file(path)
        if identity(path)!=before:
            raise ValueError('Analysis asset changed during hashing')
        if actual!=pin:
            return False
        if len(self.entries)>=MAX_ENTRIES:
            raise ValueError('Efficiency cache capacity exceeded')
        self.entries[key]={'sha256':pin,'identity':before,'checked_epoch':self.now}
        self.checked+=1
        return True

    def report(self):
        return {'schema':SCHEMA,'training_authorized':False,'entries':self.entries}


def empty():
    return {'schema':SCHEMA,'training_authorized':False,'entries':{}}
