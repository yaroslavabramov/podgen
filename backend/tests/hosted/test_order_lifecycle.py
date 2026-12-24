"""One hosted order crosses HTTP, the durable queue, engine, player and acceptance."""

import hashlib
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
from queue import SimpleQueue
from threading import get_ident
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from podgen.domain.dispatch import is_hosted
from podgen.episodes.production import providers
from podgen.persistence.database import one
from podgen.web.jobs import COMMANDS, CONTROL, JobExecution
from podgen.web.worker import Worker
from tests.episode_production_support import REPORT, ScriptRecognizer, Speech
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.support.web_worker import running

from .browser import client, create_show, episode_body, login, prefix
from .queue_support import isolate_queue


@contextmanager
def order_sql(*databases):
    """Count the API and worker engines through the accepted download."""
    counts = Counter()

    def statement(conn, cursor, sql, params, context, many):
        counts["statements"] += 1
        if is_hosted():
            counts["worker"] += 1
            if "project_members" in sql or "web_memberships" in sql:
                counts["worker_memberships"] += 1
        if "INSERT INTO execution_entries" in sql and "FROM web_commands" in sql:
            action = "submit" if "FROM web_spend_control" in sql else "count"
            counts[action] += 1

    def transaction(*args):
        counts["transactions"] += 1

    with ExitStack() as stack:
        for engine in {db.engine for db in databases}:
            for name, listener in (("before_cursor_execute", statement), ("begin", transaction)):
                event.listen(engine, name, listener)
                stack.callback(event.remove, engine, name, listener)
        yield counts


@contextmanager
def thread_connections(database):
    """Count the pooled connections held by the calling thread."""
    owners = {}

    def checkout(connection, record, proxy):
        owners[record] = get_ident()

    def checkin(connection, record):
        owners.pop(record, None)

    pool = database.engine.pool
    with ExitStack() as stack:
        for name, listener in (("checkout", checkout), ("checkin", checkin)):
            event.listen(pool, name, listener)
            stack.callback(event.remove, pool, name, listener)
        yield lambda: list(owners.values()).count(get_ident())


def test_hosted_order_reaches_acceptance_once_as_an_editor(platform, issuer, database, repo, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    report = response(
        "completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])]
    )
    research, models, speech = Provider(response(), report), ResearchProvider(), Speech()
    monkeypatch.setattr(providers, "research_provider", lambda _: research)
    monkeypatch.setattr(
        models, "count", lambda *_: pytest.fail("unexpected remote token count"), raising=False
    )
    monkeypatch.setattr(providers, "model_provider", lambda _: models)
    monkeypatch.setattr(providers, "audio_transport", lambda: speech)
    queue = JobExecution(database, repo.objects, paid=True, poll_seconds=0.15)
    deliveries = SimpleQueue()
    worker = Worker(queue, observe=lambda job, result, _: deliveries.put((job, result)))
    with (
        order_sql(database, platform.state.database) as counts,
        isolate_queue(database),
        thread_connections(database) as held_connections,
        client(platform) as owner,
        closing(client(platform)) as editor,
        ExitStack() as stack,
    ):
        root = prefix(login(owner, issuer))
        member = login(editor, issuer)["account_id"]
        grant = owner.put(f"{root}/members/{member}", json=dict(role="editor", expected_revision=0))
        assert grant.status_code == 200, grant.text
        order = episode_body(create_show(editor, root))
        url = root + "/episodes/start"
        base = root + "/episodes/" + order["run_id"]
        admitted = editor.post(url, json=order)
        assert admitted.status_code == 202, admitted.text
        assert editor.post(url, json=order).json() == admitted.json()
        project = UUID(root.rsplit("/", 1)[-1])
        with database.read_transaction() as tx:
            job = one(
                tx,
                "SELECT * FROM web_commands WHERE project_id=:p AND run_id=:r",
                p=project,
                r=UUID(order["run_id"]),
            )
        assert job["initiator_id"] == UUID(member)
        recognizer = ScriptRecognizer(queue.repository(job), project, job["run_id"])
        monkeypatch.setattr(providers, "recognition_transport", lambda _: recognizer)
        # A thread waiting for a provider must not hold a connection. Other
        # threads may save finished speech at the same time.
        held = []

        def observe_io(provider, method):
            call = getattr(provider, method)

            def run(*args, **kwargs):
                held.append((type(provider).__name__, method, held_connections()))
                return call(*args, **kwargs)

            monkeypatch.setattr(provider, method, run)

        for provider in (research, models, speech, recognizer):
            observe_io(provider, "submit")
        observe_io(research, "get")
        stack.enter_context(running(worker))
        for lane in (COMMANDS, CONTROL, COMMANDS):
            current, result = deliveries.get(timeout=45)
            assert current["kind"] == lane.kind and current["command_id"] == job["command_id"]
        assert result["status"] == "succeeded", result["error_code"]
        episode = editor.get(base).json()
        assert episode["needs_attention"] and episode["verified_audio"] and not episode["active"]
        assert episode["status"] == "assembled"
        assert held and not any(n for _, _, n in held), held
        assert [action for action, _ in research.calls] == ["submit", "get"]
        assert models.requests and speech.calls and len(recognizer.calls) == 1

        def forbid(*args, **kwargs):
            pytest.fail("playback, acceptance or request replay repeated provider work")

        for delivery in (models, speech, recognizer, research):
            monkeypatch.setattr(delivery, "submit", forbid)
        monkeypatch.setattr(models, "count", forbid)
        monkeypatch.setattr(research, "get", forbid)
        monkeypatch.setattr("podgen.audio.media.waveform.waveform", forbid)
        revision = episode["revision"]
        media = editor.get(base + f"/media?revision={revision}").json()
        assert len(media["peaks"]) == 256
        audio_url = base + f"/audio?revision={revision}"
        first = editor.get(audio_url, headers={"Range": "bytes=0-31"})
        assert first.status_code == 206 and first.content.startswith(b"RIFF")
        decision = dict(
            command_id=str(uuid4()), operation="accept", expected_revision=revision, reason="Reviewed."
        )
        response_accepted = editor.post(base + "/commands", json=decision)
        assert response_accepted.status_code == 202, response_accepted.text
        accept, result = deliveries.get(timeout=10)
        assert accept["kind"] == CONTROL.kind and accept["operation"] == "accept"
        assert result["status"] == "succeeded"
        assert editor.post(base + "/commands", json=decision).status_code == 202
        assert editor.post(url, json=order).status_code == 202
        with database.read_transaction() as tx:
            assert not one(
                tx,
                "SELECT 1 FROM web_commands WHERE project_id=:p AND status IN ('queued','running')",
                p=project,
            )
        assert deliveries.empty()
        accepted = owner.get(base).json()
        assert accepted["status"] == "accepted" and not accepted["needs_attention"]
        assert editor.get(audio_url).status_code == 409
        recording = owner.get(base + f"/audio?revision={accepted['revision']}")
        assert recording.status_code == 200 and recording.content[:32] == first.content
        assert hashlib.sha256(recording.content).hexdigest() == media["audio_sha256"]
    assert counts["worker"] and not counts["worker_memberships"]
    assert counts["count"] == 0
    assert counts["submit"] == len(models.requests) > 0
