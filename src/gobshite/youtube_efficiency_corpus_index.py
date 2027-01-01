"""Additive derived efficiency index inside the existing research registry.

Only the automatic audit installs it. Core coverage and export remain independent.
"""
TABLE='youtube_efficiency_entries'
PREFIX='youtube_efficiency_'
TABLE_SQL="""CREATE TABLE youtube_efficiency_entries (
    clip_id TEXT PRIMARY KEY REFERENCES clips(id) ON DELETE CASCADE,
    grant_id TEXT NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    qualification_sha256 TEXT NOT NULL,
    body TEXT NOT NULL,
    expires_epoch REAL)"""
OBJECTS={TABLE:('table',TABLE_SQL),
    PREFIX+'grant_idx':('index','CREATE INDEX youtube_efficiency_grant_idx ON youtube_efficiency_entries(grant_id)'),
    PREFIX+'qualification_idx':('index','CREATE INDEX youtube_efficiency_qualification_idx ON youtube_efficiency_entries(qualification_sha256)')}

for table,column,target in (('clips','clip_id','id'),('grants','grant_id','id'),
                            ('coverage_entries','clip_id','clip_id'),('coverage_policy',None,None)):
    for event in ('INSERT','UPDATE','DELETE'):
        name=PREFIX+table+'_'+event.lower()
        if column is None:
            predicate=''
        elif event=='UPDATE':
            predicate=f' WHERE {column} IN (OLD.{target},NEW.{target})'
        else:
            side='NEW' if event=='INSERT' else 'OLD'
            predicate=f' WHERE {column}={side}.{target}'
        OBJECTS[name]=('trigger',f'CREATE TRIGGER {name} AFTER {event} ON {table} '
            f'BEGIN DELETE FROM {TABLE}{predicate}; END')


def check(db):
    actual={name:(kind,sql) for name,kind,sql in db.execute(
        "SELECT name,type,sql FROM sqlite_master WHERE substr(name,1,?)=?",
        (len(PREFIX),PREFIX))}
    if not actual:
        return False
    if actual!=OBJECTS:
        raise ValueError('Invalid publisher efficiency invalidation schema')
    return True


def ensure(db):
    if check(db):
        return
    for _,sql in OBJECTS.values():
        db.execute(sql)
    check(db)


def missing(db,qualification,limit):
    """Choose unindexed rows; the original metadata is the selection authority."""
    return db.execute("""SELECT c.id,length(CAST(c.body AS BLOB)),
        coalesce(length(CAST(c.review AS BLOB)),0),
        coalesce(length(CAST(i.body AS BLOB)),0)
        FROM clips c LEFT JOIN coverage_entries i ON i.clip_id=c.id
        LEFT JOIN youtube_efficiency_entries e ON e.clip_id=c.id
        WHERE CASE WHEN e.clip_id IS NULL THEN
            json_extract(c.body,'$.qualification_sha256')=?
            AND substr(json_extract(c.body,'$.context.origin.source_id'),1,8)='youtube-'
            ELSE 0 END
        ORDER BY c.id LIMIT ?""",(qualification,limit)).fetchall()
