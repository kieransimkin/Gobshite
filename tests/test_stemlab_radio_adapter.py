from types import SimpleNamespace
import pytest
from gobshite import radio_speech


def test_shared_summary_delegation(monkeypatch):
    observed={}
    def summarize(windows,frames,**kwargs):
        observed.update(windows=windows,frames=frames,kwargs=kwargs)
        return {"passes": True}
    monkeypatch.setattr(radio_speech,"stemlab_events",lambda: SimpleNamespace(summarize=summarize))
    cfg={"speech_event_threshold":.5,"music_event_threshold":.25,"min_clean_fraction":.8}
    assert radio_speech.summarize([{"frames":100,"speech":.9,"music":.1,"singing":.1}],100,cfg)=={"passes":True}
    assert observed=={"windows":[{"frames":100,"events":{"Speech":.9,"Music":.1,"Singing":.1}}],
                      "frames":100,"kwargs":{"speech_threshold":.5,"music_threshold":.25,"min_clean_fraction":.8}}


def test_wrong_shared_protocol_rejected(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules,"stemlab",SimpleNamespace(speech_events=SimpleNamespace(PROTOCOL="wrong")))
    with pytest.raises(RuntimeError,match="protocol"):
        radio_speech.stemlab_events()
