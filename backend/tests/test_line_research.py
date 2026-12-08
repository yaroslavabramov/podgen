"""A research line with a scripted model and reader: passes, quote binding, resume and cost."""

import json
from uuid import uuid4

import pytest

from podgen.persistence.repository import Repository
from podgen.research.hosted.contracts import Approval, LineResearchProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import approve, prepare
from podgen.research.line.engine import advance
from podgen.research.line.instructions import INSTRUCTIONS

PAGES = {
    "https://example.org/a": ("S7", "The poet wrote: Pedicabo ego vos et irrumabo, to answer his critics."),
    "https://example.org/b": ("S8", "Seneca tells that Hostius Quadra used magnifying mirrors."),
}


class Reader:
    def __init__(self):
        self.calls = []

    def read(self, url, start, window):
        self.calls.append(url)
        source_id, text = PAGES[url]
        return dict(status="resolved", source_id=source_id, start=0, end=len(text), text=text)

    def text(self, source_id):
        return next(text for sid, text in PAGES.values() if sid == source_id)


def message(text, n):
    return dict(
        id=f"resp_{n}",
        status="completed",
        output=[dict(type="message", content=[dict(type="output_text", text=text)])],
        usage=dict(input_tokens=1000, output_tokens=100, input_tokens_details=dict(cached_tokens=0)),
    )


def reading(urls, n):
    calls = [
        dict(
            type="function_call",
            call_id=f"c{n}{i}",
            name="read_url",
            arguments=json.dumps(dict(url=u, start=0)),
        )
        for i, u in enumerate(urls)
    ]
    return dict(
        id=f"resp_{n}",
        status="completed",
        output=[dict(type="web_search_call", status="completed"), *calls],
        usage=dict(input_tokens=1000, output_tokens=50, input_tokens_details=dict(cached_tokens=0)),
    )


def finding(title, url, quote):
    return dict(title=title, what="What happened.", significance="Why it matters.", url=url, quote=quote)


class Client:
    def __init__(self, replies, fail_at=None):
        self.replies, self.bodies, self.fail_at = list(replies), [], fail_at

    def create(self, body):
        self.bodies.append(body)
        if self.fail_at is not None and len(self.bodies) == self.fail_at:
            raise RuntimeError("connection lost after submission")
        return self.replies.pop(0)


@pytest.fixture
def line(repo, scope):
    project, _ = scope
    journal = ResearchJournal(Repository(repo.database, repo.objects, repo.actor_id), project, uuid4())
    config = ResearchConfig(
        run_id=journal.run_id,
        assignment=dict(user_request="Roman line", output_language="en", scope=dict(source_mode="open_web")),
        instructions=INSTRUCTIONS,
        profile=LineResearchProfile(max_passes=3, min_new_findings=1),
    )
    manifest = prepare(journal, config)
    approve(
        journal,
        Approval(
            request_hash=manifest["request_hash"], reason="fixture", accepts_variable_provider_cost=True
        ),
    )
    return journal


FIRST = json.dumps(
    dict(
        findings=[
            finding("Catullus 16", "https://example.org/a", "Pedicabo ego vos   et irrumabo"),
            finding("Invented", "https://example.org/a", "a sentence nobody wrote"),
            finding("Unread", "https://example.org/c", "anything"),
        ],
        leads=[],
    )
)
SECOND = json.dumps(
    dict(findings=[finding("Quadra", "https://example.org/b", "magnifying mirrors")], leads=[])
)
THIRD = json.dumps(dict(findings=[], leads=[dict(description="Lex Scantinia", why_unconfirmed="no page")]))


def test_passes_bind_quotes_to_read_text_and_replay_without_new_calls(line):
    reader = Reader()
    client = Client(
        [
            reading(["https://example.org/a"], 1),
            message(FIRST, 2),
            reading(["https://example.org/b"], 3),
            message(SECOND, 4),
            message(THIRD, 5),
        ]
    )
    state = advance(line, client, reader)
    assert state["state"] == "completed"
    result = line.get("result")["line_research"]
    assert [f["title"] for f in result["findings"]] == ["Catullus 16", "Quadra"]
    assert [f["source_id"] for f in result["findings"]] == ["S7", "S8"]
    assert {r["reason"] for r in result["rejected"]} == {"quote_not_in_read_text", "url_not_read"}
    assert result["leads"][0]["description"] == "Lex Scantinia"
    second_payload = json.loads(client.bodies[2]["input"][0]["content"])
    assert second_payload["already_found"] == [dict(title="Catullus 16", what="What happened.")]
    report = line.bytes("result", line.get("result")["report_text_blob"]).decode()
    assert "Source S7: https://example.org/a" in report and "Invented" not in report
    assert line.get("result")["cost_usd"] > 0
    assert advance(line, Client([]), reader)["state"] == "completed"
    assert reader.calls == ["https://example.org/a", "https://example.org/b"]


def test_unknown_submission_outcome_is_never_sent_again(line):
    reader = Reader()
    with pytest.raises(RuntimeError):
        advance(line, Client([reading(["https://example.org/a"], 1)], fail_at=1), reader)
    later = Client([message(FIRST, 2)])
    assert advance(line, later, reader)["state"] == "outcome_unknown"
    assert later.bodies == [] and line.get("result") is None


def test_budget_forces_a_final_answer_without_tools(line, monkeypatch):
    from podgen.research.line import engine

    monkeypatch.setattr(engine.cost_budget, "microusd", lambda value: 1)
    client = Client([reading(["https://example.org/a"], 1), message(FIRST, 2)])
    assert advance(line, client, Reader())["state"] == "completed"
    assert client.bodies[1]["tool_choice"] == "none"
    assert len(client.bodies) == 2


def test_untargeted_request_research_is_answered_by_the_line_researcher(repo, scope, producer, monkeypatch):
    from uuid import UUID

    from podgen.research.line.reader import RunSourceReader
    from podgen.research.materials.resolver import ResearchMaterialResolver
    from podgen.runtime.evaluation.journal import EvaluationJournal
    from tests.test_research_material_resolver import fixture

    materials, _, acquire, fetcher = fixture(repo, scope, producer, monkeypatch)
    resolver = ResearchMaterialResolver(
        EvaluationJournal(repo, scope[0]), materials, acquire=acquire, research_backend="line-research/1"
    )
    run_id, operation = uuid4(), uuid4()
    args = dict(question="Roman inscriptions about the clock", reason="The act lacks concrete material.")
    pending = resolver.resolve(
        "request_research", args, operation_id=operation, run_id=run_id, guard=lambda: None
    )
    assert pending.result["status"] == "pending"
    child = ResearchJournal(repo, scope[0], UUID(pending.result["child_run_id"]))
    config = child.get("manifest")["config"]
    assert config["profile"]["provider"] == "line-research" and config["instructions"] == INSTRUCTIONS
    approve(
        child,
        Approval(
            request_hash=child.get("manifest")["request_hash"],
            reason="fixture",
            accepts_variable_provider_cost=True,
        ),
    )
    reader = RunSourceReader(resolver, resolver.store(run_id))
    answer = json.dumps(
        dict(findings=[finding("Hedgehog", "https://example.com/new", "Ёжик и точные часы.")], leads=[])
    )
    empty = json.dumps(dict(findings=[], leads=[]))
    client = Client([reading(["https://example.com/new"], 1), message(answer, 2), message(empty, 3)])
    assert advance(child, client, reader)["state"] == "completed"
    assert len(fetcher.calls) == 2
    done = resolver.resolve(
        "request_research", args, operation_id=operation, run_id=run_id, guard=lambda: None
    )
    assert done.result["status"] == "resolved" and done.result["report_id"] == "X1"
    assert done.result["reported_source_map"] == [
        dict(
            reported_url="https://example.com/new",
            report_numbers=[],
            source_id="S12",
            availability="available",
        )
    ]
    assert [a.source_id for a in done.admissions] == ["S12", "X1"]
    assert "Source S12: https://example.com/new" in str(done.admissions[1].text)
    assert len(fetcher.calls) == 2


def test_episode_dispatches_a_line_commission_to_the_line_runner_not_the_hosted_provider(line):
    from types import SimpleNamespace

    from podgen.episodes.production.research import advance_job

    settings = SimpleNamespace(max_research_jobs=2, accepts_variable_research_cost=True)
    config = SimpleNamespace(settings=settings, run_id=uuid4())
    parent = SimpleNamespace(repo=line.repo, project=line.project)
    seen = []

    class Hosted:
        def submit(self, *args):
            raise AssertionError("a line commission never reaches the hosted provider")

    def runner(child, approval):
        seen.append(child.run_id)
        return dict(state="completed")

    progress = {}
    assert advance_job(parent, config, progress, line.run_id, Hosted(), line=runner)["state"] == "completed"
    assert seen == [line.run_id] and progress["research_jobs"] == [str(line.run_id)]
