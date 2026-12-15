"""Shared v5 recovery test inputs and helpers."""

import json

from podgen.runtime.models.contracts import WireReply
from tests.own_plan_provider import proposal
from tests.support.listener_question_flow import QuestionFlowProvider
from tests.support.plan_author_contract import CurrentPlanProvider


class RecoveryProvider(CurrentPlanProvider):
    def __init__(self, references, packet, mode):
        super().__init__(
            ("revise", "keep"),
            invalid="fact-review" if mode == "anchor" else None,
        )
        initial = proposal(
            dict(
                material_catalog=references.aliases,
                speaker_labels=[s.label for s in packet.assignment.speakers],
            ),
            "wire",
        )
        initial["plan"]["acts"][0]["prerequisite_concepts"] = ["A prerequisite remains complete."]
        script = dict(
            utterances=[
                dict(speaker=s.label, text=f"Exact words {index}.")
                for index, s in enumerate(packet.assignment.speakers)
            ]
        )
        self.upstream = QuestionFlowProvider(initial, script, "The accepted question remains whole?")
        self.break_target = mode == "target"
        self.responses = {}

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        # Include actual short material refs in the review and its repaired version.
        if stage.startswith("plan-review") and body["text"]["format"]["name"] != "plan_target_choices":
            response = json.loads(reply.body)
            content = response["output"][0]["content"][0]
            review = json.loads(content["text"])
            for finding in review["findings"]:
                finding["material_refs"] = ["M1"]
            content["text"] = json.dumps(review, ensure_ascii=False)
            reply = WireReply(json.dumps(response, ensure_ascii=False).encode())
        self.responses[stage] = reply.body
        return reply
