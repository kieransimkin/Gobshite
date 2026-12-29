"""Synthetic source metadata and bounded descriptor regression tests."""
import pytest

from gobshite import synthesis_ingestion_evidence as evidence
from test_synthesis_linguistic_coverage import fixture, R


def test_catalogue_snapshot_retains_provenance_not_programme_claim():
    source={'id':'fixture','kind':'community-radio','evidence':'publisher',
            'references':['https://example.invalid/about']}
    result=evidence.catalogue_context(source)
    assert result['source_kind']=='community-radio'
    assert result['references']==source['references']
    assert result['catalogue_entry_sha256']==evidence.q.digest(source)
    assert result['programme_origin']=='review-required'
    assert evidence.catalogue_context({**source,'evidence':'directory'}) is None


def test_descriptors_use_duration_weighted_complete_intervals():
    obs=fixture()
    obs['waveform']=[{'start':0,'end':R,'clipped_frame_fraction':.3,'zero_frame_fraction':.0},
                     {'start':R,'end':3*R,'clipped_frame_fraction':.0,'zero_frame_fraction':.3}]
    obs['events']={'intervals':[{'start':0,'end':3*R,
                               'scores':{'Speech':.9,'Music':.1,'Singing':.0}}]}
    result=evidence.describe(obs)
    assert result['waveform']=={'clipped_frame_fraction':.1,'zero_frame_fraction':.2}
    assert result['events']['speech_mean_score']==.9
    assert result['pitch']['high_confidence_frames']==25
    assert result['word_rate']['aligned_word_hypotheses']==2
    assert result['word_rate']['words_per_clip_minute']==40
    assert result['context_verified'] is False
    assert 'How' not in str(result)


def test_missing_and_incomplete_evidence_stays_unknown():
    obs=fixture()
    obs['waveform']=[{'start':0,'end':R,'clipped_frame_fraction':0.,'zero_frame_fraction':0.}]
    obs['pitch']['frames'].reverse()
    obs['asr']['flags']=['decoder-repetition']
    result=evidence.describe(obs)
    assert all(result[k] is None for k in ('waveform','events','pitch','word_rate'))


def test_invalid_clock_rejected():
    obs=fixture()
    obs['end']=1
    with pytest.raises(ValueError,match='clock'):
        evidence.describe(obs)
