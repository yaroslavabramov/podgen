from dataclasses import replace
from uuid import UUID, uuid4

import pytest

import podgen.runtime.editorial.workflow as episode_editorial_policy
from podgen.domain.errors import ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.research import reserve_job
from podgen.episodes.production.topic import initial_research_id
from podgen.web.config import LongEpisodeLimits


def test_hour_limits_are_offered_bounded_and_pinned_on_admission(web, show_body):
    client, store, config, _ = web
    preset = config.presets["local"]
    show = client.post("/api/shows", json=show_body).json()
    offer = LongEpisodeLimits(min_minutes=60, max_research_jobs=5, writing_max_cost_usd="10.00")
    config.presets["local"] = replace(preset, long_episode_limits=offer)
    public = client.get("/api/session").json()["presets"][0]
    assert public["hash"] == show["preset_hash"]
    limits = public["long_episode_limits"]
    body = dict(
        run_id=str(uuid4()),
        show_id=show["id"],
        show_revision=1,
        topic="Question",
        minutes=60,
        knowledge_cutoff="2026-12-15",
        max_research_jobs=limits["max_research_jobs"],
        writing_max_cost_usd=limits["writing_max_cost_usd"],
    )
    url = "/api/episodes/start"
    for change in (dict(minutes=59), dict(max_research_jobs=6)):
        denied = client.post(url, json=dict(body, **change))
        assert denied.status_code == 422 and denied.json()["code"] == "episode_research_limit_unavailable"
    assert client.get("/api/episodes").json()["items"] == []
    response = client.post(url, json=body)
    assert response.status_code == 202, response.text
    row = ProductionJournal(store.repo, store.project, UUID(body["run_id"])).read()
    production = ProductionConfig.model_validate(row["configuration"])
    assert row["progress"][episode_editorial_policy.INITIAL_COST_KEY] == "10.00"
    progress = row["progress"]
    ids = [initial_research_id(production), *(uuid4() for _ in range(4))]
    for job in ids:
        assert reserve_job(production, progress, job)
        assert not reserve_job(production, progress, str(job))
    with pytest.raises(ContractError, match="episode_research_job_allowance_exhausted"):
        reserve_job(production, progress, uuid4())
    assert progress["research_jobs"] == list(map(str, ids))
    config.presets["local"] = preset
    assert client.post(url, json=body).json()["command_id"] == response.json()["command_id"]
    assert client.post(url, json=dict(body, max_research_jobs=3)).status_code == 409
    assert client.post(url, json=dict(body, run_id=str(uuid4()))).status_code == 422
