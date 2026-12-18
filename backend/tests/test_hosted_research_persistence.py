import json
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.repository import Repository
from podgen.research.hosted.contracts import Approval, GeminiProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import advance, approve, prepare
from tests.hosted_research_support import Provider, response


def test_research_journal_survives_reopen_and_enforces_project_scope(repo, scope, monkeypatch):
    project, _ = scope
    run = uuid4()
    production_repo = Repository(repo.database, repo.objects, repo.actor_id)
    journal = ResearchJournal(production_repo, project, run)
    monkeypatch.setenv("RESEARCH_FIXTURE_KEY", "fixture")
    config = ResearchConfig(
        run_id=run,
        assignment={
            "user_request": "Тема исследования",
            "output_language": "ru",
            "scope": {"source_mode": "open_web"},
        },
        instructions="Research this topic.",
        profile=GeminiProfile(agent="deep-research-preview-04-2026", credential_env="RESEARCH_FIXTURE_KEY"),
    )
    manifest = prepare(journal, config)
    approve(
        journal,
        Approval(
            request_hash=manifest["request_hash"],
            reason="Fixture approval",
            accepts_variable_provider_cost=True,
        ),
    )
    raw = response(
        "completed", steps=[dict(type="model_output", content=[dict(type="text", text="Полный отчёт.")])]
    )
    provider = Provider(response(), raw)
    assert advance(journal, provider)["state"] == "in_progress"
    reopened = ResearchJournal(production_repo, project, run)
    assert advance(reopened, provider)["state"] == "completed"
    assert [name for name, _ in provider.calls] == ["submit", "get"]
    result = reopened.get("result")
    assert reopened.bytes("result", result["report_text_blob"]).decode() == "Полный отчёт."
    assert json.loads(reopened.bytes("result", result["raw_response_blob"]))["id"] == "job/one"
    stranger = ResearchJournal(Repository(repo.database, repo.objects, uuid4()), project, run)
    with pytest.raises(AccessDenied):
        stranger.get("result")
    with pytest.raises(AccessDenied):
        production_repo.read_runtime_blob(
            project, reopened.ref("manifest"), BlobRef.model_validate(result["report_text_blob"])
        )


def test_handoff_and_request_rollback_together(repo, scope, monkeypatch):
    project = scope[0]
    child = ResearchJournal(repo, project, uuid4())
    parent = ResearchJournal(repo, project, uuid4())
    link = (parent.ref("handoff"), dict(request_ref=child.ref("manifest").model_dump(mode="json")))
    value = dict(request={"assignment": "synthetic"})

    def interrupt(*args):
        raise RuntimeError("interrupted before research head")

    with monkeypatch.context() as patch:
        patch.setattr(child, "_insert_head", interrupt)
        with pytest.raises(RuntimeError, match="interrupted before research head"):
            child.create_manifest(value, handoff=link)
    assert child.head() is None
    assert child.get("manifest") is None
    assert parent.get("handoff") is None

    manifest = child.create_manifest(value, handoff=link)
    assert child.get("manifest") == manifest
    assert parent.get("handoff") == link[1]
    assert child.head()["revision"] == 0


def test_report_registration_rolls_back_with_interrupted_publication(repo, scope, monkeypatch):
    from hashlib import sha256

    project = scope[0]
    journal = ResearchJournal(repo, project, uuid4())
    append = journal._append
    text = "report " + str(uuid4())

    def interrupt(tx, records):
        append(tx, records)
        raise RuntimeError("report interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(journal, "_append", interrupt)
        with pytest.raises(RuntimeError, match="report interrupted"):
            journal.publish_report(text, dict(status="completed"))
    assert journal.get("result") is None
    with repo.database.read_transaction() as tx:
        assert (
            one(
                tx,
                "SELECT 1 FROM blobs WHERE project_id=:p AND sha256=:sha",
                p=project,
                sha=sha256(text.encode()).hexdigest(),
            )
            is None
        )
    journal.publish_report(text, dict(status="completed"))
    assert journal.bytes("result", journal.get("result")["report_text_blob"]) == text.encode()
