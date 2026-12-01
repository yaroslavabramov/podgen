"""Catalog provisioning is shared, durable and unavailable to browser generation."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import query
from podgen.web.casting.samples import VoiceSamples, specification
from podgen.web.config import Preset
from podgen.web_voice_samples_cli import provision
from tests.episode_production_support import Speech


def test_shared_sample_reuses_exact_audio_across_presets_and_serves_ranges(web):
    client, store, config, _ = web
    samples = VoiceSamples(store)
    first = config.presets["local"]
    other = Preset("renamed", "Another show", first.config)
    speech = Speech()
    assert samples.ensure(first, "fresh", speech)["status"] == "prepared"
    assert samples.ensure(other, "fresh", speech)["status"] == "reused"
    assert len(speech.calls) == 1
    assert specification(store, first, "fresh")[0] == specification(store, other, "fresh")[0]
    page = samples.attach(other, [dict(id="fresh", name="Fresh"), dict(id="missing", name="Missing")])
    assert page[0]["has_sample"] and not page[1]["has_sample"]
    response = client.get("/api/voices/fresh/sample?preset=local", headers={"Range": "bytes=0-99"})
    assert response.status_code == 206 and len(response.content) == 100
    assert client.post("/api/voices/fresh/prepare", json={}).status_code in (404, 405)
    assert client.get("/api/voices/missing/sample?preset=local").status_code == 409
    # Immutable publication plus fresh authorization, never permission inferred from its URL.
    with store.repo.database.transaction() as tx:
        query(
            tx,
            "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
            p=store.project,
            a=store.repo.actor_id,
        )
    assert client.get("/api/voices/fresh/sample?preset=local").status_code == 404


def test_batch_deduplicates_presets_preflights_budget_and_reuses_published_work(web):
    _, store, config, _ = web
    samples = VoiceSamples(store)
    first = config.presets["local"]
    other = Preset("other", "Other", first.config)

    class Voices:
        def list(self, *a, **k):
            return dict(items=[dict(id="one"), dict(id="two")], next_cursor=None)

    speech = Speech()
    with pytest.raises(ContractError, match="voice_catalog_batch_exceeds_spending_limit"):
        provision(
            samples, [first, other], Voices(), max_cost_usd=Decimal("0"), transport_factory=lambda: speech
        )
    assert speech.calls == []
    result = provision(
        samples, [first, other], Voices(), max_cost_usd=Decimal("1"), transport_factory=lambda: speech
    )
    assert result["voices"] == 2 and result["reused"] == 0 and len(speech.calls) == 2
    result = provision(
        samples, [first, other], Voices(), max_cost_usd=Decimal("0"), transport_factory=lambda: speech
    )
    assert result["reused"] == 2 and result["results"] == [] and len(speech.calls) == 2


def test_unknown_outcome_cannot_publish_or_repeat_synthesis(web):
    _, store, config, _ = web
    samples = VoiceSamples(store)

    class Unknown:
        calls = 0

        def submit(self, *args):
            self.calls += 1
            raise RuntimeError("lost acknowledgement")

    transport = Unknown()
    with pytest.raises(RuntimeError):
        samples.ensure(config.presets["local"], "fresh", transport)
    with pytest.raises(ContractError, match="voice_catalog_sample_outcome_unknown"):
        samples.ensure(config.presets["local"], "fresh", transport)
    assert transport.calls == 1
    key, *_ = specification(store, config.presets["local"], "fresh")
    assert samples.rows([key]) == {}


def test_concurrent_sample_build_has_one_native_submit_and_one_publication(web):
    _, store, config, _ = web
    samples = VoiceSamples(store)
    speech = Speech()

    def attempt(_):
        try:
            return samples.ensure(config.presets["local"], "fresh", speech)
        except Conflict as error:
            assert error.code == "evaluation_run_busy"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert any(results)
    assert samples.ensure(config.presets["local"], "fresh", speech)["status"] == "reused"
    assert len(speech.calls) == 1
