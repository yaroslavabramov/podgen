"""Shared listener question flow test inputs and helpers."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from podgen.writing.plan_views import candidate_view
from podgen.writing.projection_versions import CURRENT
from tests.author_responses import author_response
from tests.planning_choice_cases import answer_requested_selection


def current_planner_reply(source):
    """A synthetic V9 planner chooses a new final moment while retaining the archived episode answer."""
    reply = candidate_view(source, projection_version=CURRENT)
    reply["plan"]["ending"] = dict(
        last_moment="Последний документ закрывают на строке с датой наблюдения.",
        why_end_here="Читатель уже может сопоставить дату с тем, что было известно героям.",
        promises_to_close=reply["plan"]["ending"]["promises_to_close"],
    )
    return reply


class QuestionFlowProvider:
    def __init__(self, initial, draft, question):
        self.initial = initial
        self.draft = draft
        self.question = question
        self.accepted = deepcopy(initial)
        if question is not None:
            self.accepted["plan"]["main_question"] = question
        self.requests = []

    def count(self, body):
        return WireReply(b'{"input_tokens":100}')

    def submit(self, body, *, client_request_id):
        self.requests.append(deepcopy(body))
        stage = body["metadata"]["podgen_stage"]
        if stage in ("plan", "plan-revise"):
            output = self.initial if stage == "plan" else self.accepted
        elif stage.startswith("plan-review"):
            change = self.question is not None and stage == "plan-review"
            output = dict(
                decision="revise" if change else "accept",
                decision_reason=self.initial["plan"]["listener_promise"],
                listener_answer=self.initial["plan"]["working_answer"],
                strengths=[],
                findings=[
                    dict(
                        targets=["/plan/main_question"],
                        priority="important",
                        observation=self.initial["plan"]["main_question"],
                        requested_change=self.question,
                        preserve=[],
                        material_refs=[],
                    )
                ]
                if change
                else [],
                research_requests=[],
                duration_note=self.initial["plan"]["duration_strategy"]["assumptions"][0],
            )
            if "important_limits" in body["text"]["format"]["schema"]["properties"]:
                output["important_limits"] = []
        elif stage == "draft":
            output = self.draft
        elif stage == "review":
            output = dict(
                reading_mode="informed",
                recommendation="keep",
                listener_answer=self.initial["plan"]["working_answer"],
                important_limits=[],
                strengths=[],
                findings=[],
                research_requests=[],
                duration_note=self.initial["plan"]["duration_strategy"]["assumptions"][0],
            )
        else:
            raise AssertionError("No rewrite or further generation authorized in this test")
        output = answer_requested_selection(output, body)
        return WireReply(
            json.dumps(
                dict(
                    id="resp_" + stage.replace("-", "_"),
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(
                            type="message",
                            role="assistant",
                            content=[dict(type="output_text", text=author_response(body, output))],
                        )
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                ),
                ensure_ascii=False,
            ).encode()
        )
