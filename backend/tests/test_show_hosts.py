from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.topic import speakers
from tests.support.show_hosts import hosts, settings


def test_hosts_need_one_teller_and_a_bounded_listener():
    pair = hosts()
    assert pair.host("listener").speaker_id == "АННА"
    teller = pair.hosts[0].model_dump()
    with pytest.raises(ValidationError, match="one_teller_and_one_listener"):
        hosts(hosts=[teller, dict(teller, speaker_id="Б")])
    listener = dict(pair.hosts[1].model_dump(), knowledge_boundary=None)
    with pytest.raises(ValidationError, match="listening_host_requires_knowledge_boundary"):
        hosts(hosts=[teller, listener])


def test_dialogue_episode_takes_its_speakers_from_the_show_hosts():
    config = ProductionConfig(
        run_id=uuid4(), topic="t", format="dialogue", hosts=hosts(), settings=settings()
    )
    assert [s["label"] for s in speakers(config)] == ["ПАВЕЛ", "АННА"]
    with pytest.raises(ValidationError, match="dialogue_episode_requires_show_hosts"):
        ProductionConfig(run_id=uuid4(), topic="t", format="dialogue", settings=settings())
    with pytest.raises(ValidationError, match="dialogue_episode_requires_show_hosts"):
        ProductionConfig(run_id=uuid4(), topic="t", hosts=hosts(), settings=settings())


def test_solo_configuration_keeps_its_saved_shape():
    config = ProductionConfig(run_id=uuid4(), topic="t", settings=settings())
    assert "hosts" not in config.model_dump(mode="json")
    assert [s["label"] for s in speakers(config)] == ["РАССКАЗЧИК"]


def test_dialogue_assignment_carries_no_single_narrator_duration_estimate():
    from types import SimpleNamespace

    from podgen.episodes.production.topic import assignment

    config = ProductionConfig(
        run_id=uuid4(), topic="t", format="dialogue", hosts=hosts(), settings=settings()
    )
    reference = SimpleNamespace(estimate=object())
    object.__setattr__(config.settings, "duration_reference", reference)
    assert assignment(config).duration_estimate is None
