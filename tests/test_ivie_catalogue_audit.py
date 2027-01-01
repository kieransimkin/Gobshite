"""Synthetic offline IViE catalogue count and provenance checks."""
import json
import pytest
from gobshite import ivie_catalogue_audit as audit
from gobshite import licensed_speech_pending as cv


def catalogue(rows,declared=None):
    header='<tr>'+''.join('<th>'+v+'</th>' for v in audit.HEADER)+'</tr>'
    body=''.join('<tr>'+''.join('<td>'+v+'</td>' for v in row)+'</tr>' for row in rows)
    count=len(rows) if declared is None else declared
    return (f'<html><p>{count} records found.</p><table>{header}{body}</table></html>').encode()


ROWS=[
    ('<a href="remote.wav">test1.wav</a>','Liverpool','Free conversation','1','1','XX','Female'),
    ('test2.wav','Liverpool','Sentence','2','1','XX','Female'),
    ('test3.wav','Newcastle','Sentence','1','2','YY','Male'),
    ('test4.wav','Belfast','Free conversation','1','3','ZZ','Female'),
]


def test_counts_only_catalogue_audit(owned_tmp):
    raw=catalogue(ROWS)
    pin=cv.sha(raw)
    report=audit.inspect(raw,snapshot_sha256=pin,gaps={'northern-ireland':1})
    assert report['catalogue_records']==4
    assert report['varieties'][0]['variety']=='Belfast'
    assert report['varieties'][0]['regional_weight']==4
    liverpool=next(row for row in report['varieties'] if row['variety']=='Liverpool')
    assert liverpool['catalogue_records']==2 and liverpool['catalogue_speakers']==1
    assert liverpool['style_counts']=={'Free conversation':1,'Sentence':1}
    assert not report['acquisition_eligible'] and not report['training_authorized']
    assert not report['audio_downloaded']
    encoded=json.dumps(report)
    assert all(value not in encoded for value in ('test1.wav','remote.wav','XX','YY','ZZ'))
    snapshot=owned_tmp/'catalogue.html'
    snapshot.write_bytes(raw)
    out=owned_tmp/'audit.json'
    written=audit.audit(snapshot,out,snapshot_sha256=pin)
    assert cv.read_json(out,65536)==written
    with pytest.raises(ValueError):
        audit.audit(snapshot,out,snapshot_sha256=pin)


@pytest.mark.parametrize('raw',[
    catalogue(ROWS,declared=5),
    catalogue([ROWS[1],ROWS[1]]),
    catalogue([ROWS[1],('test5.wav','Belfast','Sentence','1','1','XX','Female')]),
    catalogue([('bad.wav','unknown','Sentence','1','1','XX','Female')]),
    catalogue([('https://example.invalid/x.wav','Liverpool','Sentence','1','1','XX','Female')]),
    b'<html>4 records found.</html>',
])
def test_catalogue_rejects_incomplete_conflicting_or_invalid_metadata(raw):
    with pytest.raises(ValueError):
        audit.inspect(raw,snapshot_sha256=cv.sha(raw))


def test_catalogue_requires_exact_snapshot_binding():
    raw=catalogue(ROWS)
    with pytest.raises(ValueError,match='digest differs'):
        audit.inspect(raw,snapshot_sha256='0'*64)
