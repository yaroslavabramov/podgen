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
    def read_many(self, requests, window):
        return [self.read(url, start, window) for url, start in requests]

    def __init__(self):
        self.calls = []

    def read(self, url, start, window):
        self.calls.append(url)
        source_id, text = PAGES[url]
        return dict(status="resolved", source_id=source_id, start=0, end=len(text), text=text)

    def text(self, source_id):
        return next(text for sid, text in PAGES.values() if sid == source_id)

    def source_for(self, url, saved):
        return saved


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
    return make_line(repo, scope)


def make_line(repo, scope):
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
    approved = line.get("manifest")["request"]["payload"]
    assert approved == {"user_request": "Roman line", "output_language": "en"}
    assert json.loads(client.bodies[0]["input"][0]["content"]) == approved
    second_payload = json.loads(client.bodies[2]["input"][0]["content"])
    assert "scope" not in second_payload
    assert second_payload["already_found"] == [dict(title="Catullus 16", what="What happened.")]
    report = line.bytes("result", line.get("result")["report_text_blob"]).decode()
    assert "Source S7, characters 16–44: https://example.org/a" in report and "Invented" not in report
    assert line.get("result")["cost_usd"] > 0
    assert advance(line, Client([]), reader)["state"] == "completed"
    assert reader.calls == ["https://example.org/a", "https://example.org/b"]


def test_an_interrupted_turn_is_charged_at_its_largest_price_and_replaced(line):
    reader = Reader()
    with pytest.raises(RuntimeError):  # The process died after submission; no outcome was saved.
        advance(line, Client([reading(["https://example.org/a"], 1)], fail_at=1), reader)
    assert line.get("line:1:0:request") and line.get("line:1:0:response") is None
    later = Client([reading(["https://example.org/a"], 1), message(FIRST, 2), message(THIRD, 3)])
    assert advance(line, later, reader)["state"] == "completed"
    assert later.bodies[0] == line.get("line:1:0:request:1")["body"] == line.get("line:1:0:request")["body"]
    result = line.get("result")
    assert result["usage"]["uncertain_attempts"] == 1 and result["usage"]["rejected_attempts"] == 0
    known = sum(charge(r) for r in (reading([""], 1), message(FIRST, 2), message(THIRD, 3)))
    assert result["cost_usd"] * 1_000_000 > known  # The unanswered attempt is not free.
    assert [f["title"] for f in result["line_research"]["findings"]] == ["Catullus 16"]


def charge(response):
    from podgen.runtime.evaluation import cost_budget

    return cost_budget.charge(dict(rates=cost_budget.RATES), "gpt-6.1-terra", response)


class Flaky(Client):
    def __init__(self, replies, errors):
        super().__init__(replies)
        self.errors = list(errors)

    def create(self, body):
        if self.errors and (error := self.errors.pop(0)) is not None:
            self.bodies.append(body)
            raise error
        return super().create(body)


def test_a_provider_rejection_is_retried_without_charge_and_a_lost_answer_with_one(line):
    from podgen.research.line.errors import Rejected, Unknown

    waits = []
    client = Flaky(
        [reading(["https://example.org/a"], 1), message(FIRST, 2), message(THIRD, 3)],
        [Rejected(429, "rate limited", transient=True), None, Unknown("APITimeoutError")],
    )
    assert advance(line, client, Reader(), sleep=waits.append)["state"] == "completed"
    usage = line.get("result")["usage"]
    assert (usage["rejected_attempts"], usage["uncertain_attempts"]) == (1, 1) and waits == [2, 2]
    assert line.get("line:1:0:failure")["outcome"] == "rejected"
    assert line.get("line:1:1:failure")["outcome"] == "unknown"
    assert len(client.bodies) == 5
    # A replay reads the journal: the same accounting, no provider call.
    assert advance(line, Client([]), Reader())["state"] == "completed"


def test_a_failing_provider_stops_the_invocation_and_the_line_resumes_later(line):
    from podgen.research.line.errors import Unknown

    down = Flaky([], [Unknown("ConnectError")] * 5)
    stopped = advance(line, down, Reader(), sleep=lambda seconds: None)
    assert stopped["state"] == "provider_unavailable" and len(down.bodies) == 3
    assert line.get("result") is None
    client = Client([reading(["https://example.org/a"], 1), message(FIRST, 2), message(THIRD, 3)])
    assert advance(line, client, Reader(), sleep=lambda seconds: None)["state"] == "completed"
    assert line.get("result")["usage"]["uncertain_attempts"] == 3


def test_a_request_the_provider_refuses_as_invalid_is_reported_not_repeated_in_a_loop(line):
    from podgen.domain.errors import ContractError
    from podgen.research.line.errors import Rejected

    client = Flaky([], [Rejected(400, "bad tool schema", transient=False)] * 3)
    with pytest.raises(ContractError, match="line_research_request_rejected_400"):
        advance(line, client, Reader())
    assert len(client.bodies) == 1


def test_malformed_tool_arguments_and_a_malformed_answer_never_stop_the_line(line):
    broken = reading(["https://example.org/a"], 1)
    broken["output"][1]["arguments"] = "{not json"
    client = Client([broken, message("I could not produce JSON.", 2)])
    assert advance(line, client, Reader())["state"] == "completed"
    assert json.loads(client.bodies[1]["input"][0]["output"])["status"] == "invalid_arguments"
    result = line.get("result")
    assert result["line_research"]["findings"] == []
    assert result["usage"]["passes"] == [dict(index=1, turns=2, output_error="not_findings_json")]


def test_an_indexing_error_during_the_wait_keeps_the_paid_answer(line):
    class Broken(Indexer):
        def step(self):
            raise OSError("disk")

        def fail(self, error):
            self.events.append("failed")

    indexer = Broken()
    client = SlowClient([reading(["https://example.org/a"], 1), message(FIRST, 2), message(THIRD, 3)])
    assert advance(line, client, AdmittingReader(indexer), indexer=indexer)["state"] == "completed"
    assert "failed" in indexer.events and line.get("line:1:0:response")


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
    assert "Source S12, characters 0–18: https://example.com/new" in str(done.admissions[1].text)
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


class Indexer:
    def __init__(self):
        self.events, self.added, self.left = [], [], 0

    def add(self, admission):
        self.added.append(admission.source_id)
        self.left += 3

    def step(self):
        if not self.left:
            return False
        self.left -= 1
        self.events.append("step")
        return True

    def pause(self):
        self.events.append("pause")

    def fail(self, error):
        raise error

    def drain(self):
        try:
            while self.step():
                pass
        except OSError:
            pass
        self.events.append("drained")

    diagnostics = []


class AdmittingReader(Reader):
    def __init__(self, indexer):
        super().__init__()
        self.indexer = indexer

    def read(self, url, start, window):
        result = super().read(url, start, window)
        from types import SimpleNamespace

        self.indexer.add(SimpleNamespace(source_id=result["source_id"]))
        return result

    def admissions(self):
        return []


class SlowClient(Client):
    def create(self, body):
        import time

        time.sleep(0.05)
        return super().create(body)


def test_pages_are_indexed_while_the_next_turn_waits_and_drained_before_the_result(line):
    indexer = Indexer()
    client = SlowClient([reading(["https://example.org/a"], 1), message(FIRST, 2), message(THIRD, 3)])
    assert advance(line, client, AdmittingReader(indexer), indexer=indexer)["state"] == "completed"
    assert indexer.added == ["S7"]
    # The read happened after turn one; its batches run during turn two and stop at the answer.
    assert indexer.events[0] == "pause" and "step" in indexer.events[1:] and indexer.events[-1] == "drained"
    result = line.get("result")["line_research"]
    assert result["findings"][0]["start"] == PAGES["https://example.org/a"][1].index("Pedicabo")
    report = line.bytes("result", line.get("result")["report_text_blob"]).decode()
    assert "Source S7, characters" in report


@pytest.mark.parametrize("backend", ["line-research/1", "line-research/4"])
def test_the_planner_search_reuses_pages_the_researcher_indexed(repo, scope, producer, monkeypatch, backend):
    from uuid import UUID

    from podgen.research.line.indexing import RunIndexer
    from podgen.research.line.reader import RunSourceReader
    from podgen.research.materials.resolver import ResearchMaterialResolver
    from podgen.retrieval.config import streaming_profile
    from podgen.runtime.evaluation.journal import EvaluationJournal
    from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
    from podgen.writing.source_tools import SourceCorpus
    from tests.source_search_support import TinyModels
    from tests.test_research_material_resolver import fixture

    materials, _, acquire, _ = fixture(repo, scope, producer, monkeypatch)
    journal, profile, run_id = EvaluationJournal(repo, scope[0]), streaming_profile(), uuid4()

    def stage_search(network):
        monkeypatch.setattr("podgen.retrieval.streaming.models", lambda _: network)
        index = StreamingSearchIndex(journal, materials.shared_ref, profile, run_id=run_id)
        return SourceCorpus(materials, retrieval=profile, index=index)

    stage_search(TinyModels())  # The planner's first stage indexed the original dossier.
    resolver = ResearchMaterialResolver(journal, materials, acquire=acquire, research_backend=backend)
    args = dict(question="Hedgehogs and clocks", reason="The act lacks concrete material.")
    operation = uuid4()
    pending = resolver.resolve(
        "request_research", args, operation_id=operation, run_id=run_id, guard=lambda: None
    )
    child = ResearchJournal(repo, scope[0], UUID(pending.result["child_run_id"]))
    approve(
        child,
        Approval(
            request_hash=child.get("manifest")["request_hash"],
            reason="fixture",
            accepts_variable_provider_cost=True,
        ),
    )
    network = TinyModels()
    indexer = RunIndexer(
        StreamingSearchIndex(journal, materials.shared_ref, profile, run_id=run_id), profile, network
    )
    reader = RunSourceReader(resolver, resolver.store(run_id), admitted=indexer.add)
    answer = json.dumps(
        dict(findings=[finding("Hedgehog", "https://example.com/new", "Ёжик и точные часы.")], leads=[])
    )
    empty = json.dumps(dict(findings=[], leads=[]))
    replies = [reading(["https://example.com/new"], 1), message(answer, 2), message(empty, 3)]
    if backend == "line-research/4":
        # A reported URL also reaches the index when the model did not call read_url.
        replies = [
            message(json.dumps(dict(findings=[dict(what="A clock.", url="https://example.com/new")])), 1)
        ]
    client = Client(replies)
    assert advance(child, client, reader, indexer=indexer)["state"] == "completed"
    assert network.embedded > 0 and indexer.diagnostics == []
    resolver.resolve("request_research", args, operation_id=operation, run_id=run_id, guard=lambda: None)
    materials.runtime_admissions[:] = resolver.restore(run_id=run_id, guard=lambda: None)
    resumed = TinyModels()
    corpus = stage_search(resumed)
    assert "S12" in corpus.documents and resumed.embedded == 0


def test_the_archive_holds_every_attempt_and_the_priced_status(line, tmp_path):
    from podgen.research.hosted.export import export
    from podgen.research.line.errors import Unknown

    client = Flaky([reading(["https://example.org/a"], 1), message(THIRD, 2)], [Unknown("ConnectError")])
    advance(line, client, Reader(), sleep=lambda seconds: None)
    state = export(line, tmp_path / "line")
    names = sorted(p.name for p in (tmp_path / "line" / "turns").iterdir())
    assert names == [
        "line-1-0-failure.json",
        "line-1-0-request-1.json",
        "line-1-0-request.json",
        "line-1-0-response-1.json",
        "line-1-0-tools.json",
        "line-1-1-request.json",
        "line-1-1-response.json",
    ]
    assert state["state"] == "completed" and state["cost_usd"] == line.get("result")["cost_usd"] > 0
    assert "User payload:" in (tmp_path / "line" / "request.txt").read_text()


def bound_question(repo, scope, producer, monkeypatch):
    from podgen.research.materials.report_navigation import VERSION as DELIVERY
    from podgen.research.materials.resolver import ResearchMaterialResolver
    from podgen.runtime.evaluation.journal import EvaluationJournal
    from tests.test_bound_research_orders import request
    from tests.test_research_material_resolver import fixture

    materials, _, acquire, fetcher = fixture(repo, scope, producer, monkeypatch)

    def resolver(backend):
        return ResearchMaterialResolver(
            EvaluationJournal(repo, scope[0]),
            materials,
            acquire=acquire,
            research_backend=backend,
            report_delivery=DELIVERY,
        )

    def ask(backend, run_id, operation=None):
        return resolver(backend).resolve(
            "request_research",
            request(),
            operation_id=operation or uuid4(),
            run_id=run_id,
            guard=lambda: None,
        )

    return resolver, ask, fetcher


def approved(repo, scope, pending):
    from uuid import UUID

    child = ResearchJournal(repo, scope[0], UUID(pending.result["child_run_id"]))
    approve(
        child,
        Approval(
            request_hash=child.get("manifest")["request_hash"],
            reason="fixture",
            accepts_variable_provider_cost=True,
        ),
    )
    return child


NEW = "https://example.com/new"
ANSWER = json.dumps(dict(findings=[finding("Hedgehog", NEW, "Ёжик и точные часы.")], leads=[]))


def test_a_question_bound_to_the_script_is_one_shared_order_the_researcher_executes(
    repo, scope, producer, monkeypatch
):
    from uuid import UUID

    from podgen.research.line import pinning
    from podgen.research.line.instructions import BOUND_INSTRUCTIONS
    from podgen.research.line.reader import RunSourceReader

    resolver, ask, fetcher = bound_question(repo, scope, producer, monkeypatch)
    # Without the researcher, and with one pinned for open questions only, the order is the hosted one.
    hosted = [ask(backend, uuid4()).result for backend in (None, pinning.OPEN_QUESTIONS)]
    assert hosted[0]["research_order_id"] == hosted[1]["research_order_id"]
    assert hosted[0]["child_run_id"] == hosted[1]["child_run_id"]
    hosted_child = ResearchJournal(repo, scope[0], UUID(hosted[0]["child_run_id"]))
    assert hosted_child.get("manifest")["config"]["profile"].get("provider", "gemini") == "gemini"

    first_run, operation = uuid4(), uuid4()
    pending = ask(pinning.BOUND_QUESTIONS, first_run, operation)
    assert pending.result["status"] == "pending"
    assert pending.result["contract"] == "targeted-research-handoff/2" and pending.result["script_binding"]
    assert pending.result["research_order_id"] != hosted[0]["research_order_id"]
    child = approved(repo, scope, pending)
    config = child.get("manifest")["config"]
    assert config["instructions"] == BOUND_INSTRUCTIONS and config["profile"]["provider"] == "line-research"
    assert config["profile"]["max_passes"] == 1 and set(config["assignment"]["script_context"]) == {
        "anchors",
        "utterances",
    }
    # The shared ledger names the executor that actually runs the order.
    ledger = ResearchJournal(repo, scope[0], UUID(resolver(None).preparation["research_run_id"]))
    order = ledger.get("research-order:" + pending.result["research_order_id"])
    assert order["scope"]["instructions"] == BOUND_INSTRUCTIONS
    assert order["scope"]["profile"] == config["profile"]

    reader = RunSourceReader(resolver(pinning.BOUND_QUESTIONS), resolver(None).store(first_run))
    client = Client([reading([NEW], 1), message(ANSWER, 2)])
    assert advance(child, client, reader)["state"] == "completed" and len(client.bodies) == 2
    fetched = len(fetcher.calls)
    done = ask(pinning.BOUND_QUESTIONS, first_run, operation).result
    assert done["status"] == "resolved" and done["report_id"] == "X1"
    # The report cites the page by URL; this run, which read it, maps it to its own source.
    assert f"Source: {NEW}" in done["report_excerpt"]["text"] and "S12" not in done["report_excerpt"]["text"]
    assert [row["source_id"] for row in done["sources"]] == ["S12"]

    # Another run asking the same question about the same script receives the same completed order:
    # no second commission, no model call, no page fetched. The page is not its source until it asks.
    other = ask(pinning.BOUND_QUESTIONS, uuid4()).result
    assert other["status"] == "resolved" and other["research_order_id"] == done["research_order_id"]
    assert other["report_excerpt"] == done["report_excerpt"]
    assert [row.get("source_id") for row in other["sources"]] == [None]
    assert len(client.bodies) == 2 and len(fetcher.calls) == fetched


def test_a_shared_order_resumed_by_another_run_binds_its_reads_to_that_runs_sources(
    repo, scope, producer, monkeypatch
):
    from podgen.research.line import pinning
    from podgen.research.line.reader import RunSourceReader
    from tests.source_acquisition_support import document

    resolver, ask, fetcher = bound_question(repo, scope, producer, monkeypatch)
    other_page = "https://example.com/other"
    fetcher.documents[other_page] = document("Другая страница о часах. " * 100, url=other_page)
    first_run, second_run = uuid4(), uuid4()
    child = approved(repo, scope, ask(pinning.BOUND_QUESTIONS, first_run))
    first = RunSourceReader(resolver(pinning.BOUND_QUESTIONS), resolver(None).store(first_run))
    with pytest.raises(RuntimeError):  # The first run read the page, then died before the answer.
        advance(child, Client([reading([NEW], 1)], fail_at=2), first)
    assert child.get("line:1:0:tools")["outputs"][0]["result"]["source_id"] == "S12"

    # In the second run S12 already names a different page.
    second = RunSourceReader(resolver(pinning.BOUND_QUESTIONS), resolver(None).store(second_run))
    assert second.read(other_page, 0, 100)["source_id"] == "S12"
    ask(pinning.BOUND_QUESTIONS, second_run)
    client = Client([message(ANSWER, 2)])
    assert advance(child, client, second)["state"] == "completed"
    findings = child.get("result")["line_research"]["findings"]
    # The quote was checked in the second run's own copy of the page, under that run's name.
    assert [(f["source_id"], f["start"]) for f in findings] == [("S13", 0)]
    assert child.get("result")["usage"]["passes"][0]["rejected"] == 0
