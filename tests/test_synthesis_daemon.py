"""Full daemon wiring regression: no network or actual model inference."""
from threading import Event

from gobshite.daemon import JobService
from gobshite.workbench import ModelSettings
from gobshite import synthesis_schedule


def test_synthesis_discovery_is_host_opt_in(owned_tmp, monkeypatch):
    for key in ('GOBSHITE_RADIO_ASR_SCHEDULE', 'GOBSHITE_RADIO_ASR_QUEUE',
                'GOBSHITE_RADIO_PIPELINE', 'GOBSHITE_SYNTHESIS_COLLECTION_PLAN', synthesis_schedule.ENV):
        monkeypatch.delenv(key, raising=False)
    service = JobService(owned_tmp/'disabled', ModelSettings())
    try:
        assert service.synthesis_schedule is None
    finally:
        service.close()
    called = Event()
    class FakeSchedule:
        def __init__(self, state, *, config):
            assert config == 'private-fixture-config'
            assert state.name == '.gobshite'
        def tick(self, release_model, *, stopping):
            assert callable(release_model) and not stopping()
            called.set()
            return False
    monkeypatch.setattr(synthesis_schedule, 'SynthesisSchedule', FakeSchedule)
    monkeypatch.setenv(synthesis_schedule.ENV, 'private-fixture-config')
    service = JobService(owned_tmp/'enabled', ModelSettings())
    try:
        service.start()
        assert called.wait(5)
    finally:
        service.close()


def test_collection_plan_is_host_opt_in(owned_tmp, monkeypatch):
    from gobshite import synthesis_collection_plan
    for key in ('GOBSHITE_RADIO_ASR_SCHEDULE', 'GOBSHITE_RADIO_ASR_QUEUE',
                'GOBSHITE_RADIO_PIPELINE', synthesis_schedule.ENV, synthesis_collection_plan.ENV):
        monkeypatch.delenv(key, raising=False)
    called = Event()

    class FakePlan:
        def __init__(self, state, *, config):
            assert config == 'private-plan-fixture'
            assert state.name == '.gobshite'

        def tick(self, release_model, *, stopping):
            assert callable(release_model) and not stopping()
            called.set()
            return False

    monkeypatch.setattr(synthesis_collection_plan, 'CollectionPlan', FakePlan)
    monkeypatch.setenv(synthesis_collection_plan.ENV, 'private-plan-fixture')
    service = JobService(owned_tmp/'collection', ModelSettings())
    try:
        service.start()
        assert called.wait(5)
    finally:
        service.close()
    monkeypatch.setenv(synthesis_schedule.ENV, 'private-single-fixture')
    import pytest
    with pytest.raises(ValueError, match='Choose either'):
        JobService(owned_tmp/'conflicting-config', ModelSettings())
