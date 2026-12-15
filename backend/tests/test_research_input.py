"""What reaches the researcher, including resumption of an already approved commission."""

import json

import pytest
from pydantic import ValidationError

from podgen.domain.canonical import canonical_bytes, digest
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.topic import initial_research
from podgen.research.hosted.contracts import Approval, LineResearchProfile, ResearchConfig
from podgen.research.hosted.export import export
from podgen.research.hosted.service import advance, prepare
from podgen.research.line import engine
from tests.hosted_research_support import MemoryJournal, Provider, response
from tests.test_line_research import Client, Reader, message
from tests.test_show_hosts import hosts, settings


def commission():
    episode = ProductionConfig(
        run_id="34713900-a493-4ca6-a85a-9aca57080773",
        topic="Почему море солёное?",
        format="dialogue",
        hosts=hosts(),
        settings=settings(),
    )
    config = initial_research(episode)
    journal = MemoryJournal()
    journal.run_id = config.run_id
    return journal, config


def approval(request_hash):
    return Approval(request_hash=request_hash, reason="fixture", accepts_variable_provider_cost=True)


def test_initial_research_sends_one_topic_and_preserves_the_commission(monkeypatch, tmp_path):
    journal, config = commission()
    original = config.model_dump(mode="json")
    manifest = prepare(journal, config)
    assert manifest["contract"] == "hosted-research-manifest/2"
    assert manifest["config"] == original == config.model_dump(mode="json")
    assert original["assignment"]["scope"] == {"source_mode": "open_web"}
    assert original["assignment"]["main_question"] == config.assignment["user_request"]
    monkeypatch.setenv("TEST_RESEARCH_KEY", "fixture")
    provider = Provider(response())
    advance(journal, provider, approval_if_missing=approval)
    [(operation, (sent, _))] = provider.calls
    assert operation == "submit"
    assert digest(sent) == journal.get("approval")["approval"]["request_hash"]
    text = sent["body"]["input"]
    instructions, payload = text.split("\n\nUser payload:\n")
    assert instructions == config.instructions
    assert json.loads(payload) == dict(
        user_request="Почему море солёное?",
        output_language="ru",
        audience=config.assignment["audience"],
        episode=config.assignment["episode"],
    )
    export(journal, tmp_path)
    assert (tmp_path / "request.txt").read_text() == text


def test_distinct_question_and_editorial_limits_survive():
    journal, config = commission()
    config.assignment["main_question"] = "Куда девается соль?"
    config.assignment["scope"]["period"] = "2020–2024"
    text = prepare(journal, config)["request"]["body"]["input"]
    payload = json.loads(text.split("User payload:\n")[1])
    assert payload == dict(config.assignment, scope={"period": "2020–2024"})
    assert config.assignment["scope"]["source_mode"] == "open_web"


@pytest.mark.parametrize("scope", [None, {}, {"source_mode": "supplied_only"}])
def test_source_policy_still_applies_before_preparation(scope):
    _, config = commission()
    raw = config.model_dump(mode="json")
    raw["assignment"]["scope"] = scope
    with pytest.raises(ValidationError, match="requires_explicit_open_web_scope"):
        ResearchConfig.model_validate(raw)


@pytest.mark.parametrize("line", [False, True])
def test_legacy_submission_uses_exact_archived_payload(line, monkeypatch):
    journal, config = commission()
    payload = config.assignment
    if line:
        config = config.model_copy(update={"profile": LineResearchProfile(max_passes=1)})
        request = dict(
            kind=config.profile.version,
            model=config.profile.model,
            instructions=config.instructions,
            payload=payload,
        )
    else:
        text = (
            config.instructions
            + "\n\nUser payload:\n"
            + json.dumps(payload, ensure_ascii=False, indent=2)
            + "\n"
        )
        request = dict(method="POST", body=dict(input=text, agent=config.profile.agent))
    legacy = dict(
        contract="hosted-research-manifest/1",
        config=config.model_dump(mode="json"),
        request=request,
        request_hash=digest(request),
        request_blob=journal.blob(canonical_bytes(request)),
    )
    journal.create_manifest(legacy)
    assert prepare(journal, config) == legacy
    if line:
        client = Client([message('{"findings":[],"leads":[]}', 1)])
        engine.advance(journal, client, Reader(), approval_if_missing=approval)
        assert json.loads(client.bodies[0]["input"][0]["content"]) == payload
    else:
        monkeypatch.setenv("TEST_RESEARCH_KEY", "fixture")
        provider = Provider(response())
        advance(journal, provider, approval_if_missing=approval)
        assert provider.calls == [("submit", (request, "fixture"))]


def test_hosted_dispatch_cannot_approve_or_submit_a_line_job():
    from podgen.research.hosted.commission import LineResearchRequired

    journal, config = commission()
    prepare(journal, config.model_copy(update={"profile": LineResearchProfile()}))
    provider = Provider()
    with pytest.raises(LineResearchRequired):
        advance(journal, provider, approval_if_missing=approval)
    assert not journal.get("approval") and not provider.calls


def test_provider_comparison_uses_the_same_clean_assignment():
    from pathlib import Path
    from runpy import run_path

    operator = Path(__file__).resolve().parents[2] / "evals/operator/editorial-judgment/prepare_research.py"
    _, config = commission()
    inputs = run_path(str(operator))["requests"](config)
    text = inputs["exa"]["query"]
    assert text == "\n\n".join(inputs["valyu"].values())
    assert text.count(config.assignment["user_request"]) == 1
    assert not any(key in text for key in ("source_mode", "open_web", "main_question", "user's scope"))
