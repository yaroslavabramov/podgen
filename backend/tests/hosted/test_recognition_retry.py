"""Recover a refused recognition through real browser admission, queue and native journals."""

from uuid import UUID, uuid4, uuid5

import pytest

from podgen.audio.http import HttpReceipt
from podgen.domain.dispatch import bind
from podgen.episodes.production import providers
from podgen.persistence.database import query
from podgen.runtime.evaluation.audio.fidelity import service
from podgen.runtime.evaluation.audio.fidelity.contracts import prefix as audit_prefix
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.web.jobs import COMMANDS, LeaseLost, Queue
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.support.audio_fidelity_evaluation import ASR, setup
from tests.support.web_worker import expire, saved

from .browser import client, create_show, episode_body, login, prefix
from .funding_support import credit
from .queue_support import isolate_queue


def test_retry_contract_declares_explicit_paid_consent(platform):
    schema = platform.openapi()["components"]["schemas"]["HostedCommandInput"]
    field = schema["properties"]["retry_recognition"]
    assert field["type"] == "boolean" and field["default"] is False
    assert all(term in field["description"] for term in ("resume", "reason", "paid", "revision"))


def test_archived_provider_rejection_requires_proof_before_authorizing_a_retry(monkeypatch):
    journal, config = setup(monkeypatch)
    gateway = ASR(HttpReceipt(503, {}, b"unknown", 5))
    assert service.run(journal, config, gateway) == "provider_rejected"

    def unexpected(*args):
        pytest.fail("An ambiguous archived receipt cannot authorize a paid retry")

    with bind(unexpected, hosted=True):
        assert service.run(journal, config, gateway, retry_if_rejected=unexpected) == "outcome_unknown"
    assert len(gateway.calls) == 1


class Recognition(ScriptRecognizer):
    def __init__(self, *args, failures):
        super().__init__(*args)
        self.failures = iter(failures)
        self.requests = []

    def submit(self, request, body, credential):
        self.requests.append((request, body))
        failure = next(self.failures, None)
        return failure or super().submit(request, body, credential)


def _quote(browser, url, body):
    quoted = browser.post(url + "/quote", json=body)
    assert quoted.status_code == 200, quoted.text
    return dict(json=body, headers={"X-Podgen-Quote": quoted.json()["quote_hash"]})


def _retry(revision):
    return dict(
        command_id=str(uuid4()),
        operation="resume",
        expected_revision=revision,
        retry_recognition=True,
        reason="The provider has confirmed restored access.",
    )


def _terminal(browser, base, issue):
    detail = browser.get(base).json()
    assert detail["status"] == "needs_attention" and detail["error_code"] == issue
    for consent in (False, True):
        body = dict(_retry(detail["revision"]), retry_recognition=consent)
        reply = browser.post(base + "/commands/quote", json=body)
        assert reply.status_code == 409 and reply.json()["code"] == "episode_recognition_retry_unavailable"


def _consent(browser, url, revision):
    body = _retry(revision)
    quote = url + "/quote"
    plain = browser.post(quote, json=dict(body, retry_recognition=False))
    assert plain.status_code == 409 and plain.json()["code"] == "episode_recognition_retry_required"
    assert browser.post(quote, json=dict(body, operation="run")).status_code == 422
    assert browser.post(quote, json={k: v for k, v in body.items() if k != "reason"}).status_code == 422
    assert browser.post(quote, json=dict(body, reason="  ")).status_code == 422
    assert browser.post(quote, json=dict(body, retry_recognition="true")).status_code == 422
    assert browser.post(quote, json=dict(body, expected_revision=revision - 1)).status_code == 409
    consent = _quote(browser, url, body)
    assert browser.post(url, json=body).status_code == 409
    assert browser.post(url, json=dict(body, reason="Changed"), headers=consent["headers"]).status_code == 409
    assert browser.post(url, **consent).status_code == 202
    assert browser.post(url, **consent).json()["status"] == "queued"
    assert (
        browser.post(url, json=dict(body, retry_recognition=False), headers=consent["headers"]).status_code
        == 409
    )
    return consent


def _recover_saved_response(monkeypatch, browser, base, queue, retry, worker, consent):
    def lose_lease(*args):
        raise LeaseLost()

    url = base + "/commands"
    with monkeypatch.context() as lost:
        lost.setattr(service, "process", lose_lease)
        assert worker.execute(retry) is None
    expire(queue, retry)
    queue.next_delay({COMMANDS})
    assert saved(queue, retry)["status"] == "interrupted"
    assert browser.post(url, **consent).json()["status"] == "interrupted"
    body = dict(_retry(browser.get(base).json()["revision"]), reason="Recover after interruption.")
    recovery = _quote(browser, url, body)
    assert browser.post(url, **recovery).status_code == 202
    completed = worker.execute(queue.claim())
    assert completed["status"] == "succeeded", completed["error_code"]
    assert browser.post(url, **recovery).json()["status"] == "succeeded"
    assert browser.get(base).json()["status"] == "assembled"


DENIED = HttpReceipt(402, {}, b"credit required", 5)
PARTIAL = HttpReceipt(402, {}, b"interrupted", 5, False, "ReadTimeout")
TIMEOUT = HttpReceipt(408, {}, b"delivery uncertain", 5)


@pytest.mark.parametrize(
    "failures",
    [(DENIED,), (DENIED, DENIED), (PARTIAL,), (TIMEOUT,)],
    ids=["adopt-saved-response", "one-retry-only", "partial", "unknown"],
)
def test_hosted_recognition_retry(platform, issuer, database, repo, monkeypatch, failures):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    research = Provider(
        response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])])
    )
    models, speech = ResearchProvider(), Speech()
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    queue = Queue(database, repo.objects, funding=platform.state.funding, paid=True)
    queue.funding.policy.limits.max_dispatches["audio_recognition"] = 2
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        project = UUID(session["workspaces"][0]["project_id"])
        root = prefix(session)
        credit(database, project, 30)
        order = episode_body(create_show(browser, root))
        start = root + "/episodes/start"
        assert browser.post(start, **_quote(browser, start, order)).status_code == 202
        job = queue.claim()
        native = queue.repository(job)
        recognizer = Recognition(native, project, job["run_id"], failures=failures)
        monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
        worker = Worker(queue)
        first = worker.execute(job)
        assert first["status"] == "failed" and len(recognizer.requests) == 1, first["error_code"]
        base = root + "/episodes/" + order["run_id"]
        url = base + "/commands"
        if failures[0] in (PARTIAL, TIMEOUT):
            _terminal(browser, base, "provider_outcome_unknown")
            assert browser.get(root + "/funding").json()["held_credits"] == 30
            assert queue.claim() is None and len(recognizer.requests) == 1
            return
        detail = browser.get(base).json()
        assert detail["error_code"] == "episode_audio_verification_provider_rejected"
        with monkeypatch.context() as limited:
            limited.setitem(queue.funding.policy.limits.max_dispatches, "audio_recognition", 1)
            denied = browser.post(url + "/quote", json=_retry(detail["revision"]))
            assert denied.status_code == 422 and denied.json()["code"] == "provider_allowance_exceeded"
        assert browser.get(root + "/funding").json()["held_credits"] == 0
        prior = len(models.requests), len(speech.calls)
        consent = _consent(browser, url, detail["revision"])
        retry = queue.claim()
        if len(failures) == 2:
            assert worker.execute(retry)["status"] == "failed"
            _terminal(browser, base, "episode_audio_verification_retry_exhausted")
            assert browser.get(root + "/funding").json()["available_credits"] == 30
        else:
            _recover_saved_response(monkeypatch, browser, base, queue, retry, worker, consent)
            wallet = browser.get(root + "/funding").json()
            assert wallet["available_credits"] == wallet["held_credits"] == 0
            assert [entry["kind"] for entry in wallet["entries"]].count("capture") == 1
        assert queue.claim() is None and len(research.calls) == 1
        assert (len(models.requests), len(speech.calls)) == prior
        assert len(recognizer.requests) == 2 and recognizer.requests[0] == recognizer.requests[1]
        audio = AudioJournal(native, project, uuid5(job["run_id"], "audio-render/2"))
        key = audit_prefix(uuid5(job["run_id"], "audio-verification/1:0"))
        approval = audio.get(key + ":retry:1:authorization")
        assert approval["policy"]["reason"] == consent["json"]["reason"]
        with database.read_transaction() as tx:
            physical = (
                query(
                    tx,
                    """SELECT physical_id FROM web_provider_dispatches
                   WHERE project_id=:p AND action='audio_recognition'""",
                    p=project,
                )
                .scalars()
                .all()
            )
        assert len(set(physical)) == 2
