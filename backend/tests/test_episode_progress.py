"""A committed writing reservation survives interruption before child admission."""

from copy import deepcopy
from uuid import uuid4

import pytest

from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import writing
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.progress import EpisodeProgress
from tests.episode_production_support import setup_episode


def test_resume_reserved_command_before_first_dispatch(repo, scope, producer, monkeypatch):
    config, runner, hosted, models, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    prepare(repo, scope[0], config)

    class Interrupted(BaseException):
        pass

    def interrupt(command):
        assert runner.journal.read()["progress"]["writing_run_id"] == str(command.run_id)
        raise Interrupted()

    with monkeypatch.context() as patch:
        patch.setattr(runner.writer, "execute", interrupt)
        with pytest.raises(Interrupted):
            runner.run()
    saved = runner.journal.read()["progress"]
    assert len(hosted.calls) == 1 and not models.requests and not speech.calls
    identity = saved["writing_run_id"]
    assert saved["writing_runs"] == [identity]
    state = EpisodeProgress(saved)
    command = state.pending_command()
    assert state.register(command) == identity
    with pytest.raises(Conflict, match="writing_command_conflict"):
        state.register(command.model_copy(update={"case_id": "different"}))
    assert state.data == saved

    def unexpected(*args):
        pytest.fail("resuming an existing reservation must not build another command")

    monkeypatch.setattr(writing, "command", unexpected)
    done = runner.run()
    assert done["status"] == "assembled"
    assert done["progress"]["writing_commands"] == saved["writing_commands"]
    assert done["progress"]["writing_runs"] == [identity]
    assert len(hosted.calls) == len(speech.calls) == 1


def test_invalid_reservation_cannot_dispatch_a_different_child():
    identity = str(uuid4())
    saved = {
        "writing_run_id": identity,
        "writing_commands": {identity: {"run_id": str(uuid4())}},
        "writing_runs": [identity],
        "unknown_policy": {"version": "archived"},
    }
    original = deepcopy(saved)
    state = EpisodeProgress(saved)
    with pytest.raises(ContractError, match="writing_command_mismatch"):
        state.pending_command()
    with pytest.raises(Conflict, match="writing_run_changed"):
        state.complete(uuid4(), {}, 1)
    assert state.data == saved == original


def test_render_uses_live_descriptor_and_restores_after_process_loss(repo, scope, producer, monkeypatch):
    from podgen.episodes.production import audio

    config, runner, hosted, models, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    prepare(repo, scope[0], config)
    original = audio.render
    handoffs = []

    class Interrupted(BaseException):
        pass

    def render(*args, validated, **kwargs):
        handoffs.append(validated)
        if len(handoffs) == 1:
            raise Interrupted()
        return original(*args, validated=validated, **kwargs)

    monkeypatch.setattr(audio, "render", render)
    with pytest.raises(Interrupted):
        runner.run()
    progress = runner.journal.read()["progress"]
    assert str(handoffs[0].run_id) == progress["writing_run_id"]
    assert handoffs[0].outcome["status"] == "keep"
    requests = len(models.requests)
    assert requests and not speech.calls
    assert runner.run()["status"] == "assembled"
    assert handoffs[1:] == [None]
    assert len(models.requests) == requests
    assert len(hosted.calls) == len(speech.calls) == 1


def test_failed_transition_reports_matching_phase_and_command(repo, scope, producer, monkeypatch):
    config, runner, hosted, models, speech, _ = setup_episode(repo, scope, producer, monkeypatch)
    prepare(repo, scope[0], config)
    transition = runner.journal.transition

    def interrupt(epoch, progress, phase, status):
        if phase == "writing" and status == "running":
            raise OSError("write failed")
        return transition(epoch, progress, phase, status)

    with monkeypatch.context() as patch:
        patch.setattr(runner.journal, "transition", interrupt)
        with pytest.raises(OSError, match="write failed"):
            runner.run()
    row = runner.journal.read()
    assert (row["status"], row["phase"]) == ("needs_attention", "writing")
    identity = row["progress"]["writing_run_id"]
    assert not models.requests
    done = runner.run(resume_revision=row["revision"])
    assert done["status"] == "assembled"
    assert done["progress"]["writing_runs"] == [identity]
    assert len(hosted.calls) == len(speech.calls) == 1
