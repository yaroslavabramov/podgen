"""Bounded next-action work, durable exchange recovery."""

import json
from collections import Counter

import pytest

from podgen.domain.errors import ContractError
from podgen.research.hosted.service import advance
from podgen.research.hosted.state import latest, status
from tests.hosted_research_support import Provider, ready, response


def observe(journal, monkeypatch):
    work = Counter()
    for method in ("get", "bytes", "head", "exchange"):
        original = getattr(journal, method)

        def counted(*args, _method=method, _original=original, **kwargs):
            work[_method] += 1
            result = _original(*args, **kwargs)
            if _method == "bytes":
                work["blob_bytes_read"] += len(result)
            elif _method in ("get", "head") and result is not None:
                work["record_bytes_read"] += len(json.dumps(result).encode())
            return result

        monkeypatch.setattr(journal, method, counted)
    return work


@pytest.mark.parametrize("polls", [1, 20, 100])
def test_next_poll_and_status_do_not_read_history(monkeypatch, polls):
    journal, _ = ready(monkeypatch)
    provider = Provider(*(response(steps=[dict(content="old snapshot " * 200)]) for _ in range(polls + 2)))
    advance(journal, provider)
    for _ in range(polls):
        advance(journal, provider)
    work = observe(journal, monkeypatch)
    old = {key for key in journal.records if key.startswith("exchange:")}
    original = journal.get

    def no_history(key):
        assert key not in old, "next action must not read a previous exchange"
        return original(key)

    monkeypatch.setattr(journal, "get", no_history)
    result = advance(journal, provider)
    assert result["state"] == "in_progress" and result["submissions"] == 1
    assert work["head"] == 1 and work["exchange"] == 2 and work["bytes"] == 1
    assert work["get"] == 5
    # The only blob read is the fixed original request, never an old HTTP body.
    assert work["blob_bytes_read"] == journal.get("manifest")["request_blob"]["byte_length"]
    work.clear()
    assert status(journal)["state"] == "in_progress"
    assert work == Counter(head=1, get=2, record_bytes_read=work["record_bytes_read"])


@pytest.mark.parametrize("operation", ["submit", "get"])
def test_crash_after_intent_reopens_without_repeating_submit(monkeypatch, operation):
    journal, _ = ready(monkeypatch)
    provider = Provider(response(), RuntimeError("crash after GET intent"), response())
    if operation == "get":
        advance(journal, provider)
    else:
        provider = Provider(RuntimeError("crash after submit intent"))
    with pytest.raises(RuntimeError):
        advance(journal, provider)
    assert journal.head()["last_exchange"] == dict(
        key="exchange:2" if operation == "get" else "exchange:1",
        operation=operation,
        receipt=False,
    )
    assert advance(journal, provider)["state"] == ("in_progress" if operation == "get" else "outcome_unknown")
    assert [kind for kind, _ in provider.calls].count("submit") == 1


def test_different_job_is_durable_integrity_error_and_never_polled(monkeypatch):
    journal, _ = ready(monkeypatch)
    from podgen.research.hosted.transport import Response

    provider = Provider(response(), Response(200, {}, b'{"id":"another-job","status":"in_progress"}'))
    advance(journal, provider)
    with pytest.raises(ContractError, match="provider_job_changed"):
        advance(journal, provider)
    assert journal.get("exchange:2:receipt")
    assert journal.head()["current"]["id"] == "job/one"
    assert status(journal)["state"] == "needs_attention"
    with pytest.raises(ContractError, match="provider_job_changed"):
        advance(journal, provider)
    assert len(provider.calls) == 2


def test_completed_status_reads_no_raw_snapshots_or_history(monkeypatch):
    journal, _ = ready(monkeypatch)
    provider = Provider(
        response(
            "completed",
            steps=[dict(type="model_output", content=[dict(type="text", text="Complete report")])],
        )
    )
    advance(journal, provider)
    work = observe(journal, monkeypatch)
    for _ in range(20):
        assert status(journal)["state"] == "completed"
    assert work["head"] == 20 and work["get"] == 40 and work["bytes"] == 0
    assert advance(journal, provider)["state"] == "completed"
    assert work["bytes"] == 1  # Only manifest validation, not completed provider output.
    assert len(provider.calls) == 1


def test_completed_receipt_can_process_without_provider(monkeypatch):
    journal, _ = ready(monkeypatch)
    provider = Provider(response("completed", steps=[]))
    with pytest.raises(ContractError, match="without_report"):
        advance(journal, provider)
    assert status(journal)["state"] == "result_processing_required"
    assert latest(journal)[1]["status"] == "completed"
    with pytest.raises(ContractError, match="without_report"):
        advance(journal, provider)
    assert len(provider.calls) == 1


def test_unknown_submit_remains_unknown_after_restart(monkeypatch):
    journal, _ = ready(monkeypatch)
    provider = Provider(RuntimeError("lost acknowledgement"))
    with pytest.raises(RuntimeError):
        advance(journal, provider)
    assert status(journal)["state"] == "outcome_unknown"
    assert journal.head()["last_exchange"]["receipt"] is False
    assert advance(journal, provider)["state"] == "outcome_unknown"
    assert len(provider.calls) == 1


def test_provider_job_lives_in_the_current_cursor(monkeypatch):
    journal, _ = ready(monkeypatch)
    provider = Provider(*(response() for _ in range(21)))
    for _ in range(21):
        advance(journal, provider)
    assert "job" not in journal.records
    assert journal.head()["current"]["id"] == "job/one"
    assert [kind for kind, _ in provider.calls] == ["submit"] + ["get"] * 20


@pytest.mark.parametrize("approved", [False, True])
def test_episode_uses_one_commission_per_dispatch(monkeypatch, approved):
    from types import SimpleNamespace

    from podgen.episodes.production import research

    journal, _ = ready(monkeypatch, approved=approved)
    config = SimpleNamespace(
        run_id=journal.run_id,
        settings=SimpleNamespace(max_research_jobs=1, accepts_variable_research_cost=True),
    )
    before = journal.get("approval")
    parent = SimpleNamespace(repo=journal.repo, project=journal.project)
    monkeypatch.setattr(research, "ResearchJournal", lambda *args: journal)
    reads, get = Counter(), journal.get

    def track(key):
        reads[key] += 1
        return get(key)

    class CountingProvider(Provider):
        def execute(self, kind, *args):
            assert reads["manifest"] == reads["approval"] == 1
            return super().execute(kind, *args)

    monkeypatch.setattr(journal, "get", track)
    provider = CountingProvider(response(), response())
    progress = {}
    for _ in range(2):
        reads.clear()
        assert (
            research.advance_job(parent, config, progress, journal.run_id, provider)["state"] == "in_progress"
        )
        approval = get("approval")
        if before is not None:
            assert approval == before
        else:
            assert approval["approval"]["request_hash"] == get("manifest")["request_hash"]
            assert str(config.run_id) in approval["approval"]["reason"]
        before = approval
    assert progress["research_jobs"] == [str(journal.run_id)]
    assert [kind for kind, _ in provider.calls] == ["submit", "get"]


def test_export_pairs_receipts_in_bounded_groups_and_preserves_pending_intent(monkeypatch, tmp_path):
    from podgen.research.export import export

    journal, _ = ready(monkeypatch)
    provider = Provider(*(response() for _ in range(32)), RuntimeError("lost poll response"))
    for _ in range(32):
        advance(journal, provider)
    with pytest.raises(RuntimeError, match="lost poll response"):
        advance(journal, provider)
    groups = []
    original = journal.get_many

    def observe(keys):
        keys = tuple(keys)
        if any(key.startswith("exchange:") for key in keys):
            groups.append(keys)
        return original(keys)

    monkeypatch.setattr(journal, "get_many", observe)
    folder = tmp_path / "archive"
    export(journal, folder)
    assert [len(group) for group in groups] == [64, 2]
    for number in range(1, 34):
        path = folder / f"exchange-{number}"
        key = f"exchange:{number}"
        assert json.loads((path / "intent.json").read_text()) == journal.records[key + ":intent"]
        if number == 33:
            assert not (path / "receipt.json").exists() and not (path / "response.bin").exists()
        else:
            receipt = journal.records[key + ":receipt"]
            assert json.loads((path / "receipt.json").read_text()) == receipt
            assert (path / "response.bin").read_bytes() == journal.bytes(
                key + ":receipt", receipt["raw_response_blob"]
            )
