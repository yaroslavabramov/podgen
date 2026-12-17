"""Dispatch pause through real ModelStep publication and cold recovery."""

import json
from types import SimpleNamespace

import pytest

from podgen.domain.dispatch import DispatchStopped, before_external, bind, publishing
from podgen.episodes.production.control import ProductionPaused
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.model_turns import TurnJournal
from podgen.runtime.models.contracts import WireReply
from tests.support.model_step_publication import run, setup


@pytest.mark.parametrize("at_commit", [True, False])
@pytest.mark.parametrize("stop_at", ["model_submit", "after_submit"])
def test_pause_keeps_received_response_and_never_repeats_paid_work(repo, scope, stop_at, at_commit):
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    calls = dict(submit=0)
    paused = False

    def submit(body, **options):
        nonlocal paused
        calls["submit"] += 1
        paused = stop_at == "after_submit"
        return WireReply(
            json.dumps(
                dict(
                    id="resp_pause",
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[],
                    usage=dict(input_tokens=100, output_tokens=10),
                )
            ).encode()
        )

    def check(kind, identity):
        if paused or kind == stop_at:
            raise ProductionPaused()

    provider = SimpleNamespace(submit=submit)
    gateway = ModelGateway(tj, lambda _: provider)
    with bind(check, commit=(lambda tx, kind, identity: check(kind, identity)) if at_commit else None):
        if stop_at == "after_submit":
            assert (
                run(
                    gateway,
                    turn,
                    profile,
                    limits,
                    prepared_phase=phase,
                    request_snapshot=snapshot,
                    manifest_snapshot=manifest,
                )["usage"]["output_tokens"]
                == 10
            )
            with pytest.raises(ProductionPaused):
                before_external("next_action", "next")
        else:
            with pytest.raises(ProductionPaused):
                run(
                    gateway,
                    turn,
                    profile,
                    limits,
                    prepared_phase=phase,
                    request_snapshot=snapshot,
                    manifest_snapshot=manifest,
                )
    fresh = WritingJournal(repo, scope[0])
    events = fresh.events(root)
    kinds = [event["event_kind"] for event in events]
    assert calls["submit"] == int(stop_at == "after_submit")
    if stop_at == "model_submit":
        assert "submit_intent" not in kinds
        assert not TurnJournal(fresh, fresh.invocation(root["run_id"], "draft"), 0)._row()
    if stop_at == "after_submit":
        assert kinds.count("provider_response") == 1


def test_unrecorded_intent_never_permits_dispatch():
    def reject(*args):
        pytest.fail("no SQL write expected")

    with bind(reject, commit=reject), pytest.raises(DispatchStopped, match="intent_not_inserted"):
        with publishing("model_submit", "missing"):
            pass


@pytest.mark.parametrize("superseded", [False, True])
def test_episode_change_before_publication_stops_intent_in_same_commit(
    repo, scope, producer, monkeypatch, superseded
):
    from podgen.episodes.production import control
    from podgen.persistence.private_journal import store as writer
    from tests.episode_production_support import setup_episode

    config, runner, *_ = setup_episode(repo, scope, producer, monkeypatch)
    owner = runner.journal
    owner.prepare(config)
    epoch = owner.claim()["epoch"]
    journal, root, tj, turn, phase, snapshot, manifest, profile, limits, _ = setup(repo, scope)
    publish = writer.publish_with_refresh
    stopped = []

    def interrupt(*args, **kwargs):
        if not stopped:
            stopped.append(owner.claim() if superseded else owner.request("paused"))
        return publish(*args, **kwargs)

    def unexpected(*args):
        pytest.fail("a stale owner made an external request")

    monkeypatch.setattr(writer, "publish_with_refresh", interrupt)
    provider = SimpleNamespace(submit=unexpected)
    # The commit itself must check the episode, even after preparation.
    monkeypatch.setattr(owner, "check_dispatch", lambda *_: pytest.fail("detached guard"))
    with (
        control.bind(owner, epoch),
        pytest.raises(control.ProductionSuperseded if superseded else ProductionPaused),
    ):
        run(
            ModelGateway(tj, lambda _: provider),
            turn,
            profile,
            limits,
            prepared_phase=phase,
            request_snapshot=snapshot,
            manifest_snapshot=manifest,
        )
    assert stopped
    assert all(event["event_kind"] != "submit_intent" for event in journal.events(root))
