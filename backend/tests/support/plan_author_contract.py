"""Shared plan author contract test inputs and helpers."""

import json

from podgen.runtime.models.contracts import WireReply
from tests.support.independent_readings import ReadingProvider


class CurrentPlanProvider(ReadingProvider):
    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        if body["metadata"]["podgen_stage"].startswith("plan-review"):
            response = json.loads(reply.body)
            content = response["output"][0]["content"][0]
            review = json.loads(content["text"])
            content["text"] = json.dumps(review, ensure_ascii=False)
            return WireReply(json.dumps(response, ensure_ascii=False).encode())
        return reply
