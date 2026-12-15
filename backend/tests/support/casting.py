"""Offline voices and conversation provider shared by the web API tests."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response
from tests.own_plan_provider import proposal
from tests.planning_choice_cases import answer_requested_selection
from tests.reading_audit_cases import report
from tests.support.dialogue_recording import Studio
from tests.support.editorial_independence import payload
from tests.support.independent_readings import ReadingProvider


class Voices:
    def validate(self, preset, cast):
        pass

    def get(self, preset, identity):
        return dict(id=identity, display_name=identity)


class ConversationProvider(ReadingProvider):
    def __init__(self):
        super().__init__()
        self.studio = Studio()

    def submit(self, body, *, client_request_id):
        if body["metadata"].get("podgen_recording_role"):
            self.requests.append(body)
            return self.studio.submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        self.requests.append(deepcopy(body))
        data = payload(body)
        if stage == "plan":
            output = proposal(
                dict(
                    material_catalog=data["material_catalog"],
                    speaker_labels=[s["label"] for s in data["assignment"]["speakers"]],
                ),
                stage,
            )
            output.pop("limitations", None)
            own = output["plan"]
            for act in own["acts"]:
                act.pop("limitations_to_voice", None)
            own["duration_strategy"]["estimated_seconds_range"] = dict(min_seconds=81, max_seconds=99)
            own["ending"] = dict(
                last_moment="Друзья приехали заранее.",
                why_end_here="История завершена.",
                promises_to_close=[],
            )
            output = answer_requested_selection(output, body)
        elif stage == "plan-qualifications":
            output = {"findings": []}
        elif stage.startswith("plan-review"):
            output = dict(
                decision="accept",
                decision_reason="Offline separate plan inspection.",
                listener_answer="The story is supported.",
                strengths=[],
                findings=[],
                research_requests=[],
                duration_note="No timed reading.",
            )
        else:
            fact = stage.startswith("fact-review")
            script = dict(
                utterances=[
                    {k: v for k, v in r.items() if k != "index"} for r in data["script"]["utterances"]
                ]
            )
            context = data["audit_context"]
            output = report(
                script,
                fact=fact,
                context=context,
                source_id=context["packet_evidence_index"][0]["evidence_id"] if fact else "B1",
            )
            if fact:
                for area in output["audit"]["areas"]:
                    if area["status"] == "unchecked":
                        area.update(
                            status="not_applicable", explanation="No such claim in this synthetic fixture."
                        )
        serialized = author_response(body, output)
        from jsonschema import Draft202012Validator

        errors = list(
            Draft202012Validator(body["text"]["format"]["schema"]).iter_errors(json.loads(serialized))
        )
        assert not errors, [(list(e.path), e.message) for e in errors]
        return WireReply(
            json.dumps(
                dict(
                    id="resp_offline_" + stage,
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(
                            type="message",
                            role="assistant",
                            content=[dict(type="output_text", text=serialized)],
                        )
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                ),
                ensure_ascii=False,
            ).encode()
        )
