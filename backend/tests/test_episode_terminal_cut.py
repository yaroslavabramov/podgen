"""A paused episode can finish one addressed cut without repeating paid work."""

import json
from copy import deepcopy
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

from podgen import episode_cli
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.prepare import prepare
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import read_outcome
from podgen.runtime.evaluation.request_payload import request_payload
from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response
from tests.episode_production_support import setup_episode
from tests.reading_audit_cases import report
from tests.test_episode_editorial_recovery import UnresolvedProvider

REPETITION = "This last sentence repeats the same point."


class TerminalCutProvider(UnresolvedProvider):
    third_run_id = None
    cut_run_id = None
    decline = False

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        run_id = body["metadata"]["podgen_run_id"]
        if run_id == self.cut_run_id and stage == "revise-1":
            self.requests.append(deepcopy(body))
            data = request_payload(body)
            assert data["revision_operation"]["targets"] == [
                dict(target_id="T1", utterance_index=0, text=REPETITION)
            ]
            value = dict(
                edits=[] if self.decline else [dict(operation="delete", target_id="T1")],
                composition_update=None,
                decline_reason="The cut would break the transition." if self.decline else None,
            )
            envelope = dict(
                id="resp_terminal-cut-author",
                status="completed",
                model=body["model"],
                metadata=body["metadata"],
                output=[dict(type="message", role="assistant", content=[dict(type="output_text")])],
                usage=dict(input_tokens=100, output_tokens=100),
            )
            return rewrite_reply(body, envelope, value)
        reply = super().submit(body, client_request_id=client_request_id)
        if run_id != self.third_run_id:
            return reply
        envelope = json.loads(reply.body)
        if stage == "revise-1":
            response = json.loads(envelope["output"][0]["content"][0]["text"])["result"]
            response["edits"][0]["text"] += " " + REPETITION
            return rewrite_reply(body, envelope, response)
        if stage == "reader-review-1":
            data = request_payload(body)
            script = dict(
                utterances=[
                    {k: v for k, v in row.items() if k != "index"} for row in data["script"]["utterances"]
                ]
            )
            response = report(script, context=data["audit_context"], required=True)
            anchors = [dict(utterance_index=0, quote=REPETITION)]
            response["findings"][0].update(
                dimension="repetition",
                requested_change="Remove the quoted repetition and preserve the earlier wording.",
                anchors=anchors,
            )
            response["revision_scope"]["anchors"] = anchors
            return rewrite_reply(body, envelope, response)
        return reply


def rewrite_reply(body, envelope, value):
    serialized = author_response(body, value)
    Draft202012Validator(body["text"]["format"]["schema"]).validate(json.loads(serialized))
    envelope["output"][0]["content"][0]["text"] = serialized
    return WireReply(json.dumps(envelope).encode())


def admit(repo, project, runner, stopped, *options):
    args = episode_cli.parser().parse_args(
        [
            "--run-id",
            str(runner.journal.run_id),
            "continue-editorial",
            "--expected-revision",
            str(stopped["revision"]),
            "--reason",
            "Resolve the last reader finding.",
            "--additional-input-tokens",
            "600000",
            "--additional-output-tokens",
            "60000",
            *options,
        ]
    )
    return episode_cli.operate(args, repo, project)


@pytest.mark.parametrize("decline", [False, True])
def test_paused_episode_finishes_or_records_author_decline(repo, scope, producer, monkeypatch, decline):
    models = TerminalCutProvider()
    config, runner, hosted, _, speech, fetcher = setup_episode(
        repo, scope, producer, monkeypatch, models=models
    )
    prepare(repo, scope[0], config)
    with pytest.raises(ContractError, match="independent_review_revision_limit_exhausted"):
        runner.run()
    models.third_run_id = admit(repo, scope[0], runner, runner.journal.read())["writing_run_id"]
    models.allow_finish = True
    with pytest.raises(ContractError, match="independent_review_revision_limit_exhausted"):
        runner.run()
    runner.journal.request("paused")
    stopped = runner.run()
    assert stopped["status"] == "paused" and stopped["progress"]["revisions_used"] == 3
    prior = len(hosted.calls), len(models.requests), len(speech.calls), len(fetcher.calls)
    admitted = admit(repo, scope[0], runner, stopped, "--terminal-cut")
    assert admit(repo, scope[0], runner, stopped, "--terminal-cut") == admitted
    with runner.journal.lock(), pytest.raises(Conflict, match="busy"):
        admit(repo, scope[0], runner, stopped, "--terminal-cut")
    assert prior == (len(hosted.calls), len(models.requests), len(speech.calls), len(fetcher.calls))
    models.cut_run_id = admitted["writing_run_id"]
    models.decline = decline
    runner.journal.request("running")
    evaluation = EvaluationJournal(repo, scope[0])
    parent = read_outcome(evaluation, UUID(models.third_run_id))
    if decline:
        for _ in range(2):
            with pytest.raises(ContractError, match="terminal_editorial_cut_declined"):
                runner.run()
        assert len(speech.calls) == prior[2]
        assert read_outcome(evaluation, UUID(models.cut_run_id)) is None
        assert [r["metadata"]["podgen_stage"] for r in models.requests[prior[1] :]] == ["revise-1"]
    else:
        kept = runner.run()
        assert kept["status"] == "assembled" and kept["progress"]["revisions_used"] == 4
        outcome = read_outcome(evaluation, UUID(models.cut_run_id))
        trimmed = deepcopy(parent["output"])
        trimmed["utterances"][0]["text"] = trimmed["utterances"][0]["text"].removesuffix(" " + REPETITION)
        assert outcome["output"] == trimmed
        assert [r["metadata"]["podgen_stage"] for r in models.requests[prior[1] :]] == [
            "revise-1",
            "reader-review-1",
            "fact-review-1",
        ]
        assert runner.run() == kept
        assert len(speech.calls) == prior[2] + 1
    assert (len(hosted.calls), len(fetcher.calls)) == (prior[0], prior[3])
    assert read_outcome(evaluation, UUID(models.third_run_id)) == parent
