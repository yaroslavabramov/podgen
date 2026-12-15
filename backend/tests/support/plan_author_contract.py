"""Shared plan author contract test inputs and helpers."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from tests.support.editorial_independence import payload
from tests.support.independent_readings import ReadingProvider


class CurrentPlanProvider(ReadingProvider):
    break_target = False

    def submit(self, body, *, client_request_id):
        if body["text"]["format"]["name"] == "plan_target_choices":
            self.requests.append(deepcopy(body))
            data = payload(body)
            assert not any("limitations_to_voice" in pointer for pointer in data["allowed_review_targets"])
            result = dict(
                choices=[
                    dict(target_id=row["target_id"], selected_path="/plan/main_question")
                    for row in data["invalid_targets"]
                ]
            )
            return WireReply(
                json.dumps(
                    dict(
                        id="resp_target_repair",
                        status="completed",
                        model=body["model"],
                        metadata=body["metadata"],
                        output=[
                            dict(
                                type="message",
                                role="assistant",
                                content=[dict(type="output_text", text=json.dumps(result))],
                            )
                        ],
                        usage=dict(input_tokens=100, output_tokens=100),
                    )
                ).encode()
            )
        reply = super().submit(body, client_request_id=client_request_id)
        if body["metadata"]["podgen_stage"].startswith("plan-review"):
            response = json.loads(reply.body)
            content = response["output"][0]["content"][0]
            review = json.loads(content["text"])
            if self.break_target and body["metadata"]["podgen_stage"] == "plan-review":
                review["findings"][0]["targets"] = ["/missing/field"]
            content["text"] = json.dumps(review, ensure_ascii=False)
            return WireReply(json.dumps(response, ensure_ascii=False).encode())
        return reply
