"""Bounded, advisory reuse and programme diversity for discovery analysis.

Uses StemLab DSP only; never deletes clips or persists audio fingerprints.
Not a reuse audit, speaker identification, or independence qualification.
"""
from collections import Counter
import time

from . import synthesis_duplicates as duplicates

CANDIDATES=12
REFERENCES=8
MAX_BYTES=48*1024**2
POLICY='stemlab-discovery-priority-v1'
LEADS={'scheduled-lead','weekly-template-lead','dated-page-lead','recurrence-template-lead'}


def programme(record):
    """Only a current publisher match is a programme diversity lead."""
    match=record.get('capture',{}).get('published_programme')
    if not isinstance(match,dict) or match.get('status') not in LEADS:
        return None
    if match.get('broadcast_identity_verified') is not False:
        return None
    row=match.get('programme')
    if not isinstance(row,dict):
        return None
    title=row.get('title')
    if not isinstance(title,str) or not 1<=len(title)<=300 or not title.isprintable():
        return None
    return ' '.join(title.casefold().split()) or None


def choose(candidates,references,limit,*,api=None):
    """Choose earliest-expiring anchor, then diverse additional candidates.

    Input rows are (id, native fingerprint or None, publisher title or None).
    Failed/inconclusive matching is unknown; suspected reuse is deferred, not
    discarded. With one analysis slot, preserve expiry-first service.
    """
    if not candidates or limit==1:
        return [r[0] for r in candidates[:limit]]
    chosen=[candidates[0]]
    remaining=list(candidates[1:])
    anchors=list(references)+chosen
    counts=Counter(row[2] for row in anchors if row[2] is not None)
    compared={}
    while remaining and len(chosen)<limit:
        def priority(row):
            states=[]
            for other in anchors:
                if api is None or row[1] is None or other[1] is None:
                    states.append('inconclusive')
                    continue
                pair=(row[0],other[0])
                if pair not in compared:
                    try:
                        status=api.compare(row[1],other[1])['status']
                    except Exception:
                        status='inconclusive'
                    compared[pair]=(status if status in ('suspected-reuse','no-match-detected','inconclusive')
                                    else 'inconclusive')
                states.append(compared[pair])
            reuse=(2 if 'suspected-reuse' in states else
                   1 if not states or 'inconclusive' in states else 0)
            # Unknown programmes do not imply diversity or identity. Prefer
            # an explicit underrepresented lead over a frequently seen one.
            title=row[2]
            programme_rank=(0,counts[title]) if title is not None and not counts[title] else (
                (1,0) if title is None else (2,counts[title]))
            return (reuse,*programme_rank)
        best=min(range(len(remaining)),key=lambda i:priority(remaining[i]))
        row=remaining.pop(best)
        chosen.append(row)
        anchors.append(row)
        if row[2] is not None:
            counts[row[2]]+=1
    return [row[0] for row in chosen]


def prioritise(queue,pin,limit,*,api_factory=None):
    """Read a bounded live cohort; no lock held during fingerprint computation."""
    from . import synthesis_qualification as q
    q.sha(pin)
    if type(limit) is not int or not 1<=limit<=5:
        raise ValueError('Bound full-analysis batch')
    queue.active()
    queue.purge_expired()
    with queue.tx() as db:
        if db.execute('SELECT 1 FROM analyses WHERE pin != ? LIMIT 1',(pin,)).fetchone():
            raise PermissionError('Analysis policy changed; explicit discard/review required')
        candidates=[r[0] for r in db.execute("""SELECT clips.id FROM clips
            LEFT JOIN analyses ON clips.id=analyses.clip_id
            WHERE analyses.clip_id IS NULL AND expires>? ORDER BY expires,clips.id LIMIT ?""",
            (time.time(),CANDIDATES if limit>1 else 1))]
        if len(candidates)<=limit:
            return candidates
        refs=[r[0] for r in db.execute("""SELECT clips.id FROM clips JOIN analyses
            ON clips.id=analyses.clip_id WHERE expires>? ORDER BY expires DESC,clips.id LIMIT ?""",
            (time.time(),REFERENCES))]
    # No extra audio work when there is no choice to make.
    try:
        api=(api_factory or duplicates._api)()
    except (ImportError,RuntimeError,OSError):
        api=None
    used=0
    prepared={}
    for key in candidates+refs:
        queue.active()
        with queue.tx() as db:
            size=db.execute('SELECT length(pcm),expires FROM clips WHERE id=? AND expires>?',
                            (key,time.time())).fetchone()
            if size is None:
                continue
            if type(size[0]) is not int or not 0<size[0]<=25*96000*2*2:
                raise ValueError('Invalid discovery native byte count')
            if used+size[0]>MAX_BYTES:
                prepared[key]=(key,None,None,size[1])
                continue
            record,pcm,expiry=queue._read(db,key)
        used+=len(pcm)
        title=programme(record)
        fp=None
        if api is not None:
            try:
                src=record['source']
                fp=api.fingerprint(pcm,src['rate'],src['channels'])
            except Exception:
                fp=None
        del pcm
        prepared[key]=(key,fp,title,expiry)
    queue.active()
    # Rows may expire or be explicitly discarded while DSP is running.
    # Fail closed on changed identity; exclude expired records.
    with queue.tx() as db:
        live={r[0]:r[1] for r in db.execute('SELECT id,expires FROM clips WHERE expires>?',(time.time(),))}
        already={r[0] for r in db.execute('SELECT clip_id FROM analyses')}
        if db.execute('SELECT 1 FROM analyses WHERE pin != ? LIMIT 1',(pin,)).fetchone():
            raise PermissionError('Analysis policy changed during prioritisation')
        for key,row in prepared.items():
            if key in live and live[key]!=row[3]:
                raise ValueError('Discovery expiry changed during prioritisation')
        fresh=[prepared[key][:3] for key in candidates if key in prepared and key in live and key not in already]
        known=[prepared[key][:3] for key in refs if key in prepared and key in live and key in already]
        queue.active()
    return choose(fresh,known,limit,api=api)
