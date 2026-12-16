"""The hosted API stores orders. Only the confirmed worker runs native production."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

import pytest

from podgen.audio.synthesis.contracts import MODELS, HttpReceipt
from podgen.domain import cost_budget
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.persistence.database import one
from podgen.runtime.evaluation.audio import results
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.web.auditions import story
from podgen.web.config import Preset
from podgen.web.funding import FundingDenied, treasury
from podgen.web.jobs import AUDITIONS, Queue
from podgen.web.worker import Worker
from tests.episode_production_support import Speech
from tests.support.casting import ConversationProvider
from tests.support.dialogue_recording import HOSTS
from tests.support.independent_readings import ReadingProvider
from tests.support.web_worker import expire

from .browser import client, login, prefix
from .funding_support import credit
from .queue_support import isolate_queue


@pytest.fixture
def operator(operator, request):
    if getattr(request, "param", None) != "dialogue":
        return operator
    config = operator.config.model_dump(mode="json")
    config.update(format="dialogue", hosts=HOSTS)
    config["settings"]["audio_profile"]["synthesis"].update(provider="gemini", model_id=MODELS["gemini"])
    return Preset("pair", "Conversation", type(operator.config).model_validate(config))


@pytest.fixture
def preview(platform, issuer, database, repo, monkeypatch):
    queue = Queue(database, repo.objects, funding=platform.state.funding, previews=True)
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        project = UUID(session["workspaces"][0]["project_id"])
        credit(database, project, 10)
        preset = browser.get(root + "/session").json()["presets"][0]
        body = dict(
            preset_id=preset["id"],
            preset_hash=preset["hash"],
            audience="Interested listeners",
            cast=preset["default_cast"],
        )
        models = ConversationProvider() if preset["format"] == "dialogue" else ReadingProvider()
        speech = Speech()
        monkeypatch.setattr(providers, "model_provider", lambda _: models)
        monkeypatch.setattr(providers, "audio_transport", lambda: speech)
        yield SimpleNamespace(
            browser=browser,
            project=project,
            root=root,
            body=body,
            objects=repo.objects,
            url=root + "/auditions",
            queue=queue,
            models=models,
            speech=speech,
        )


def native_rows(preview):
    with preview.queue.database.read_transaction() as tx:
        return one(
            tx,
            """SELECT
                (SELECT count(*) FROM artifact_revisions WHERE project_id=:p) profiles,
                (SELECT count(*) FROM runtime_records WHERE project_id=:p) records,
                (SELECT count(*) FROM evaluation_writing_runs WHERE project_id=:p) writing,
                (SELECT count(*) FROM web_provider_dispatches WHERE project_id=:p) dispatches""",
            p=preview.project,
        )


def start(preview, saved):
    url = preview.url + "/" + saved["id"]
    approval = dict(confirmation=saved["confirmation"])
    quote = preview.browser.post(url + "/quote", json=approval)
    assert quote.status_code == 200, quote.text
    headers = {"X-Podgen-Quote": quote.json()["quote_hash"]}
    assert quote.json()["total_credits"] == 3
    confirmed = preview.browser.post(url + "/start", json=approval, headers=headers)
    assert confirmed.status_code == 202, confirmed.text
    job = preview.queue.claim(AUDITIONS)
    assert str(job["audition_id"]) == saved["id"]
    return job, url, dict(json=approval, headers=headers)


@pytest.mark.parametrize("operator", ["solo", "dialogue"], indirect=True)
def test_hosted_preview_prepare_and_worker_replay(preview, monkeypatch):
    browser, body = preview.browser, preview.body
    initial = native_rows(preview)
    with monkeypatch.context() as offline:
        for method in ("stage", "read", "iter_read", "publish"):
            offline.setattr(preview.objects, method, lambda *a, **kw: pytest.fail("object access in API"))
        prepare = preview.url + "/prepare"
        response = browser.post(prepare, json=body)
        assert response.status_code == 200, response.text
        saved = response.json()
        assert browser.post(prepare, json=body).json() == saved
        changed = browser.post(prepare, json=dict(body, audience="Returning listeners"))
        assert changed.status_code == 200 and changed.json()["id"] != saved["id"]
        job, url, consent = start(preview, saved)
    assert native_rows(preview) == initial
    assert not preview.models.requests and not preview.speech.calls
    assert job["prepared"]["version"] == "host-recording-preview/3" and "command" not in job["prepared"]
    result = Worker(preview.queue).execute(job)
    assert result["status"] == "completed", result["error_code"]
    assert preview.models.requests and len(preview.speech.calls) == 1
    journal = EvaluationJournal(preview.queue.repository(job), preview.project)
    manifest = journal.manifest(uuid5(job["audition_id"], "writing"))
    budget = cost_budget.active(manifest)
    assert budget["limit_microusd"] + cost_budget.microusd(
        job["prepared"]["production"]["settings"]["audio_profile"]["reservation_usd"]
    ) == cost_budget.microusd(job["prepared"]["max_cost_usd"])
    assert browser.get(url + "/audio").status_code == 200
    assert browser.post(url + "/start", **consent).json()["status"] == "completed"
    assert preview.queue.claim(AUDITIONS) is None
    assert browser.get(preview.root + "/funding").json()["available_credits"] == 7


@pytest.mark.parametrize(
    "audience", ["Listeners 00000000-0000-4000-8000-000000000000", "Readers of story.txt"]
)
def test_editorial_preflight_rejects_technical_identity_before_order(preview, audience):
    initial = native_rows(preview)
    result = preview.browser.post(preview.url + "/prepare", json=dict(preview.body, audience=audience))
    assert result.status_code == 422, result.text
    assert preview.browser.get(preview.url).json()["items"] == []
    assert native_rows(preview) == initial


@pytest.mark.parametrize("change", ["story", "price"])
def test_drift_after_consent_cannot_write_or_charge(preview, monkeypatch, change):
    prepare = preview.url + "/prepare"
    saved = preview.browser.post(prepare, json=preview.body).json()
    job, _, _ = start(preview, saved)
    if change == "story":
        monkeypatch.setattr(story, "TEXT", story.TEXT + " Changed.")
    else:
        monkeypatch.setattr(cost_budget, "LIMIT_USD", "6")
    initial = native_rows(preview)
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_preview_inputs_changed"
    assert native_rows(preview) == initial
    assert not preview.models.requests and not preview.speech.calls
    assert preview.browser.get(preview.root + "/funding").json()["available_credits"] == 10
    assert preview.browser.post(prepare, json=preview.body).json()["id"] != saved["id"]


def test_preview_budget_refusal_releases_hold_without_episode_continuation(preview, monkeypatch):
    monkeypatch.setattr(cost_budget, "LIMIT_USD", "0.001")
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, url, consent = start(preview, saved)
    balance = preview.root + "/funding"
    assert preview.browser.get(balance).json()["held_credits"] == 3
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "run_cost_budget_exceeded"
    assert native_rows(preview)["dispatches"] == 0
    assert not preview.models.requests and not preview.speech.calls
    assert preview.browser.post(url + "/start", **consent).status_code == 409
    wallet = preview.browser.get(balance).json()
    assert wallet["available_credits"] == 10 and wallet["held_credits"] == 0
    assert [row["kind"] for row in wallet["entries"]] == ["release", "hold", "credit"]


def test_missing_synthesis_credentials_stop_preview_before_writing(preview, monkeypatch):
    browser = preview.browser
    prepared = browser.post(preview.url + "/prepare", json=preview.body).json()
    job, url, _ = start(preview, prepared)
    with monkeypatch.context() as offline:
        offline.delenv(job["prepared"]["production"]["settings"]["audio_profile"]["credential_env"])
        stopped = Worker(preview.queue).execute(job)
    assert not preview.models.requests and not preview.speech.calls
    assert native_rows(preview)["dispatches"] == 0
    assert stopped["status"] == "interrupted"
    assert browser.get(preview.root + "/funding").json()["available_credits"] == 10
    current = browser.get(url).json()
    assert current["error_code"] == "provider_unavailable"
    resumed, _, _ = start(preview, current)
    assert Worker(preview.queue).execute(resumed)["status"] == "completed"
    assert len(preview.speech.calls) == 1


def test_local_preview_processing_failure_retains_supplier_usage_and_releases_customer_credit(
    preview, monkeypatch
):
    def fail_decode(audio):
        raise ContractError("local_media_failure")

    monkeypatch.setattr(results, "decode", fail_decode)
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_audio_processing_failed"
    [request] = preview.speech.calls
    rate = job["prepared"]["production"]["settings"]["audio_profile"]["rates"][0]
    with preview.queue.database.transaction() as tx:
        usage = treasury.usage(tx, preview.project, job["audition_id"], preview=True)
        [speech] = [row for row in usage["dispatches"] if row["action"] == "audio_submit"]
        assert speech["outcome"] == "estimated" and speech["evidence_id"]
        assert speech["amount_usd"] == Decimal(rate["usd_per_million"]) * request.text_characters / 1000000
        assert treasury.reconcile(tx, preview.project, job["admission_id"]) == dict(
            state="released", unresolved_supplier_costs=False
        )
    assert len(preview.speech.calls) == 1
    assert preview.browser.get(preview.root + "/funding").json()["available_credits"] == 10


def test_successful_http_without_valid_synthesis_output_keeps_the_reserve(preview, monkeypatch):
    monkeypatch.setattr(preview.speech, "submit", lambda *_: HttpReceipt(200, {}, b"{}", 10))
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    failed = Worker(preview.queue).execute(job)
    assert failed["error_code"] == "audition_audio_response_invalid"
    with preview.queue.database.transaction() as tx:
        assert treasury.reconcile(tx, preview.project, job["admission_id"]) == dict(
            state="held", unresolved_supplier_costs=True
        )
    assert preview.browser.get(preview.root + "/funding").json()["held_credits"] == 3


@pytest.mark.parametrize("interruption", ["response_lost", "before_decode", "codec"])
def test_interrupted_preview_can_only_process_the_original_complete_receipt(
    preview, monkeypatch, interruption
):
    browser, queue = preview.browser, preview.queue
    prepared = browser.post(preview.url + "/prepare", json=preview.body).json()
    job, url, _ = start(preview, prepared)
    submit = preview.speech.submit

    def interrupt(*args):
        if interruption == "response_lost":
            submit(*args)
        raise InterruptedError

    with monkeypatch.context() as stop:
        if interruption == "response_lost":
            stop.setattr(preview.speech, "submit", interrupt)
        else:
            stop.setattr(results, "adapter" if interruption == "before_decode" else "decode", interrupt)
        assert Worker(queue).execute(job)["status"] == "interrupted"
    current = browser.get(url).json()
    balance = preview.root + "/funding"
    assert browser.get(balance).json()["held_credits"] == 3
    with queue.database.transaction() as tx:
        usage = treasury.usage(tx, preview.project, job["audition_id"], preview=True)
        [speech] = [r for r in usage["dispatches"] if r["action"] == "audio_submit"]
        assert speech["outcome"] == ("estimated" if interruption == "codec" else "unknown")
    if interruption == "response_lost":
        blocked = browser.post(url + "/quote", json=dict(confirmation=current["confirmation"]))
        assert blocked.status_code == 409 and blocked.json()["code"] == "preview_charge_unresolved"
        assert len(preview.speech.calls) == 1
        return

    requests = len(preview.models.requests)
    resumed, _, _ = start(preview, current)
    monkeypatch.delenv(job["prepared"]["production"]["settings"]["audio_profile"]["credential_env"])
    for action in ("model_submit", "audio_submit"):
        with (
            queue.database.transaction() as tx,
            pytest.raises(FundingDenied, match="unknown_external_action"),
        ):
            queue.funding.verify(tx, resumed, kind=action, identity=speech["physical_id"])
    assert Worker(queue).execute(resumed)["status"] == "completed"
    assert len(preview.models.requests) == requests and len(preview.speech.calls) == 1
    wallet = browser.get(balance).json()
    assert wallet["available_credits"] == 7 and wallet["held_credits"] == 0
    with queue.database.transaction() as tx:
        assert treasury.reconcile(tx, preview.project, resumed["admission_id"]) == dict(
            state="captured", unresolved_supplier_costs=False
        )


def test_worker_rejects_mismatched_approval_and_altered_body(preview):
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    initial = native_rows(preview)
    other = dict(job, prepared=dict(job["prepared"], manifest_hash="0" * 64))
    with (
        preview.queue.database.transaction() as tx,
        pytest.raises(FundingDenied, match="audition_quote_changed"),
    ):
        preview.queue.funding.verify(tx, other)
    job["prepared"]["scene"]["plan"]["main_question"] = "Different question"
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_preview_inputs_changed"
    assert native_rows(preview) == initial
    assert not preview.models.requests and not preview.speech.calls


def test_restart_after_render_reuses_manifest_and_paid_receipts(preview, monkeypatch):
    browser, queue = preview.browser, preview.queue
    saved = browser.post(preview.url + "/prepare", json=preview.body).json()
    job, url, consent = start(preview, saved)

    def lose_result(job, status, code, result):
        assert status == "completed" and result["master"]
        raise InterruptedError("lost worker after rendering")

    with monkeypatch.context() as stop, pytest.raises(InterruptedError):
        stop.setattr(queue, "finish", lose_result)
        Worker(queue).execute(job)
    prior = native_rows(preview)
    requests = len(preview.models.requests)
    expire(queue, job)
    queue.next_delay({AUDITIONS})
    assert browser.post(url + "/start", **consent).status_code == 409
    restart, _, _ = start(preview, browser.get(url).json())
    result = Worker(queue).execute(restart)
    assert result["status"] == "completed", result["error_code"]
    assert native_rows(preview) == prior
    assert len(preview.models.requests) == requests and len(preview.speech.calls) == 1
    assert browser.get(preview.root + "/funding").json()["available_credits"] == 7


def test_concurrent_preparation_retains_each_context_on_one_order(preview):
    contexts = [str(uuid4()), str(uuid4())]

    def submit(context):
        result = preview.browser.post(preview.url + "/prepare", json=dict(preview.body, context_id=context))
        assert result.status_code == 200, result.text
        return result.json()["id"]

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(submit, contexts)
    assert first == second
    for value in contexts:
        page = preview.browser.get(preview.url, params=dict(context_id=value))
        assert [row["id"] for row in page.json()["items"]] == [first]
    assert native_rows(preview)["writing"] == 0
