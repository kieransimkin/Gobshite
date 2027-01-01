"""Synthetic independent timing handoff from search receipts."""
import io
import json
import wave

import pytest

from gobshite import synthesis_ivie_review as review
from test_synthesis_ivie_search import reader, acquire


def setup(tmp_path,read=None):
    source=tmp_path/'source'; source.mkdir()
    target=tmp_path/'review'; target.mkdir()
    acquire(source,read or reader([]),max_recordings=1)
    name=next(source.glob('acquisition-*.json')).name
    return source,target,name


def test_packet_excludes_prominence_and_model_outputs(tmp_path):
    source,target,name=setup(tmp_path)
    result=review.prepare(source,name,target)
    assert result['tasks']==1 and result['status_counts']=={'awaiting-review':1}
    packet=json.loads((target/result['packet']).read_bytes())
    task,=packet['tasks']
    assert task['rate']==16000 and task['frames']==48000
    assert (target/task['audio']).read_bytes()==(source/'a.wav').read_bytes()
    assert (target/task['transcript']).is_file()
    assert not list(target.glob('*.pms')) and not list(target.glob('*.f0'))
    assert 'prominence' not in repr(task) and 'speaker_group' not in repr(task)
    assert (source/result['binding']).is_file() and not (target/result['binding']).exists()
    assert review.prepare(source,name,target)==result


def test_short_native_recording_retained_but_not_queued(tmp_path):
    base=reader([])
    def read(url,limit):
        if not url.endswith('.wav'):
            return base(url,limit)
        buffer=io.BytesIO()
        with wave.open(buffer,'wb') as out:
            out.setparams((1,2,16000,32000,'NONE','not compressed'))
            out.writeframes(bytes(64000))
        return buffer.getvalue()
    source,target,name=setup(tmp_path,read)
    result=review.prepare(source,name,target)
    assert result['tasks']==0 and result['status_counts']=={'too-short-for-benchmark':1}
    assert (source/'a.wav').is_file() and not list(target.glob('*.wav'))


def test_missing_or_changed_audio_refused(tmp_path):
    source,target,name=setup(tmp_path)
    (source/'a.wav').write_bytes(b'changed')
    with pytest.raises(ValueError,match='asset missing or changed'):
        review.prepare(source,name,target)
    assert not list(target.glob('*.wav'))


def test_scope_and_receipt_checks(tmp_path):
    source,target,name=setup(tmp_path)
    with pytest.raises(ValueError,match='separate'):
        review.prepare(source,name,source)
    with pytest.raises(ValueError,match='basename'):
        review.prepare(source,'../'+name,target)
    (source/name).write_bytes(b'changed')
    with pytest.raises(ValueError,match='pinned JSON'):
        review.prepare(source,name,target)


def test_incomplete_download_does_not_become_task(tmp_path):
    source,target,name=setup(tmp_path,reader([],fail='a.pms'))
    result=review.prepare(source,name,target)
    assert result['tasks']==0 and result['status_counts']=={'incomplete-acquisition':1}


def test_dedicated_review_directory_rejects_existing_label(tmp_path):
    source,target,name=setup(tmp_path)
    (target/'unrelated.pms').write_bytes(b'labels')
    with pytest.raises(ValueError,match='dedicated reviewer directory'):
        review.prepare(source,name,target)
