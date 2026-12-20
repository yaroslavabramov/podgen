"""The hosted API stores preview orders. Only the confirmed worker synthesizes audio."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from podgen.audio.synthesis.contracts import MODELS, HttpReceipt
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.persistence.database import one
from podgen.runtime.recording import results
from podgen.web.auditions import preview as voice_preview
from podgen.web.config import Preset
from podgen.web.jobs import AUDITIONS
from podgen.web.worker import Worker
from tests.episode_production_support import Speech
from tests.support.delivery import DeliveryDriver
from tests.support.dialogue_recording import HOSTS
from tests.support.web_worker import expire

from .browser import client, login, prefix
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
    queue = DeliveryDriver(database, repo.objects, previews=True)
    with isolate_queue(database), client(platform) as browser:
        session = login(browser, issuer)
        root = prefix(session)
        project = UUID(session["workspaces"][0]["project_id"])
        preset = browser.get(root + "/session").json()["presets"][0]
        body = dict(
            preset_id=preset["id"],
            preset_hash=preset["hash"],
            audience="Interested listeners",
            cast=preset["default_cast"],
        )
        speech = Speech()
        monkeypatch.setattr(providers, "audio_transport", lambda: speech)
        yield SimpleNamespace(
            browser=browser,
            project=project,
            root=root,
            body=body,
            objects=repo.objects,
            url=root + "/auditions",
            queue=queue,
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
                (SELECT count(*) FROM execution_entries WHERE project_id=:p AND checkpoint_kind LIKE '%submit_intent') dispatches""",
            p=preview.project,
        )


def start(preview, saved):
    url = preview.url + "/" + saved["id"]
    approval = dict(confirmation=saved["confirmation"])
    confirmed = preview.browser.post(url + "/start", json=approval)
    assert confirmed.status_code == 202, confirmed.text
    job = preview.queue.claim(AUDITIONS)
    assert str(job["audition_id"]) == saved["id"]
    return job, url, dict(json=approval)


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
    assert not preview.speech.calls
    assert job["prepared"]["version"] == voice_preview.VERSION
    result = Worker(preview.queue).execute(job)
    assert result["status"] == "completed", result["error_code"]
    assert len(preview.speech.calls) == 1
    assert (
        job["prepared"]["max_cost_usd"]
        == job["prepared"]["production"]["settings"]["audio_profile"]["reservation_usd"]
    )
    assert browser.get(url + "/audio").status_code == 200
    assert browser.post(url + "/start", **consent).json()["status"] == "completed"
    assert preview.queue.claim(AUDITIONS) is None


@pytest.mark.parametrize(
    "audience", ["Listeners 00000000-0000-4000-8000-000000000000", "Readers of story.txt"]
)
def test_preview_allows_literal_identifiers_in_the_audience(preview, audience):
    initial = native_rows(preview)
    result = preview.browser.post(preview.url + "/prepare", json=dict(preview.body, audience=audience))
    assert result.status_code == 200, result.text
    assert result.json()["settings"]["audience"] == audience
    assert native_rows(preview) == initial


def test_changed_text_after_consent_cannot_charge(preview, monkeypatch):
    prepare = preview.url + "/prepare"
    saved = preview.browser.post(prepare, json=preview.body).json()
    job, _, _ = start(preview, saved)
    original = voice_preview.lines
    monkeypatch.setattr(voice_preview, "lines", lambda language: [*original(language), "Changed."])
    initial = native_rows(preview)
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_preview_inputs_changed"
    assert native_rows(preview) == initial
    assert not preview.speech.calls
    assert preview.browser.post(prepare, json=preview.body).json()["id"] != saved["id"]


def test_missing_synthesis_credentials_stop_preview_before_synthesis(preview, monkeypatch):
    browser = preview.browser
    prepared = browser.post(preview.url + "/prepare", json=preview.body).json()
    job, url, _ = start(preview, prepared)
    with monkeypatch.context() as offline:
        offline.delenv(job["prepared"]["production"]["settings"]["audio_profile"]["credential_env"])
        stopped = Worker(preview.queue).execute(job)
    assert not preview.speech.calls
    assert native_rows(preview)["dispatches"] == 0
    assert stopped["status"] == "interrupted"
    current = browser.get(url).json()
    assert current["error_code"] == "provider_unavailable"
    resumed, _, _ = start(preview, current)
    assert Worker(preview.queue).execute(resumed)["status"] == "completed"
    assert len(preview.speech.calls) == 1


def test_local_preview_processing_failure_does_not_repeat_synthesis(preview, monkeypatch):
    def fail_decode(audio):
        raise ContractError("local_media_failure")

    monkeypatch.setattr(results, "decode", fail_decode)
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_audio_processing_failed"
    assert len(preview.speech.calls) == 1


def test_successful_http_without_valid_synthesis_output_fails(preview, monkeypatch):
    monkeypatch.setattr(preview.speech, "submit", lambda *_: HttpReceipt(200, {}, b"{}", 10))
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    failed = Worker(preview.queue).execute(job)
    assert failed["error_code"] == "audition_audio_response_invalid"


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
    resumed, _, _ = start(preview, current)
    monkeypatch.delenv(job["prepared"]["production"]["settings"]["audio_profile"]["credential_env"])
    completed = Worker(queue).execute(resumed)
    if interruption == "response_lost":
        assert completed["status"] != "completed"
    else:
        assert completed["status"] == "completed"
    assert len(preview.speech.calls) == 1


def test_worker_rejects_mismatched_approval_and_altered_body(preview):
    saved = preview.browser.post(preview.url + "/prepare", json=preview.body).json()
    job, _, _ = start(preview, saved)
    initial = native_rows(preview)
    job["prepared"]["configuration"]["source"]["utterances"][0]["text"] = "Different text"
    failed = Worker(preview.queue).execute(job)
    assert failed["status"] == "failed" and failed["error_code"] == "audition_preview_inputs_changed"
    assert native_rows(preview) == initial
    assert not preview.speech.calls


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
    expire(queue, job)
    queue.recover()
    assert browser.post(url + "/start", **consent).status_code == 409
    restart, _, _ = start(preview, browser.get(url).json())
    result = Worker(queue).execute(restart)
    assert result["status"] == "completed", result["error_code"]
    assert native_rows(preview) == prior
    assert len(preview.speech.calls) == 1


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
