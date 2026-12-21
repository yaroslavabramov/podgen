"""A single solo draft survives a restart between chapters, including research turns."""

import json

import httpx2
import pytest

from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.editorial.workflow import response_schema
from podgen.runtime.evaluation.preview import preview_request
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.support.research_navigation_contract import (
    _plan,
    _profile,
)
from tests.support.research_navigation_contract import (
    research_materials as research_materials,
)
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_tool_runtime import call, final


class Interrupted(Exception):
    pass


@pytest.fixture
def solo(monkeypatch, research_materials):
    journal, _, limits, corpus = research_setup(monkeypatch)
    profile = _profile("plan")
    plan = _plan(research_materials)
    first = plan["plan"]["acts"][0]
    ids = ["first", "second", "third"]
    plan["plan"]["acts"] = [dict(first, act_id=key) for key in ids]
    journal.snapshot["response_schemas"] = {"draft": response_schema("draft", materials=research_materials)}
    body = preview_request(journal.root["run_id"], "draft", profile, research_materials, approved_plan=plan)
    journal.root["request_record_id"] = journal.store_request(body)

    def run(handler, **kwargs):
        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            gateway = ModelGateway(
                journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
            )
            return invoke(gateway, journal.root, profile, limits, **kwargs)

    return run, ids, research_materials.speaker_labels[0]


def message(result):
    item = final()
    item["content"][0]["text"] = json.dumps(dict(result=result))
    return item


@pytest.mark.parametrize("checkpoint", [False, True])
def test_one_draft_across_sections_and_restart(monkeypatch, solo, checkpoint):
    run, ids, speaker = solo
    sent, paragraphs = [], []
    if checkpoint:
        monkeypatch.setattr("podgen.runtime.models.research_window.needs_checkpoint", lambda *_: True)

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        first = next(i for i in body["input"] if i.get("role") == "user")
        payload = request_payload(dict(body, input=[first]))
        scope = payload["current_section"]
        act = scope["act_id"]
        sent.append(act)
        assert [row["act_id"] for row in payload["story"]["acts"]] == ids
        assert scope["include_opening"] == (act == ids[0])
        assert scope["include_ending"] == (act == ids[-1])
        assert payload.get("previous_spoken_text", []) == [row["text"] for row in paragraphs]
        if turn == 1:
            return answer(body, turn, [call(1)])
        assert any(i.get("type") == "function_call_output" for i in body["input"]) == (turn == 2)
        if checkpoint and turn == 2:
            assert body["tool_choice"]["tools"] == [{"type": "function", "name": "save_working_state"}]
            save = dict(
                call(2),
                name="save_working_state",
                arguments=json.dumps(dict(state="Notes", resume_state="Finish", receipt_ids=[])),
            )
            return answer(body, turn, [save])
        rows = [dict(speaker=speaker, text=f"{act} — {n}.") for n in (1, 2)]
        paragraphs.extend(rows)
        return answer(body, turn, [message(dict(utterances=rows))])

    class Guard:
        def __call__(self):
            pass

        def checkpoint(self):
            if len(sent) == (3 if checkpoint else 1):
                raise Interrupted()

    with pytest.raises(Interrupted):
        run(handler, guard=Guard())
    result = run(handler)
    assert json.loads(result) == dict(result=dict(utterances=paragraphs))
    assert run(handler) == result
    assert sent == ["first"] + ["second"] * (3 if checkpoint else 2) + ["third"]


@pytest.mark.parametrize(
    "stop",
    [
        dict(material_request=dict(question="What was observed?", why_needed="Essential to the account.")),
        dict(utterances=[dict(speaker="Unexpected speaker", text="No.")]),
    ],
)
def test_incomplete_draft_reaches_normal_validator_without_requesting_another_act(solo, stop):
    run, _, speaker = solo

    def handler(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        assert turn <= 1
        result = stop if turn else dict(utterances=[dict(speaker=speaker, text="One.")])
        return answer(body, turn, [message(result)])

    assert json.loads(run(handler)) == dict(result=stop)
