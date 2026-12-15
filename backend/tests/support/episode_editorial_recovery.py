"""Shared episode editorial recovery test inputs and helpers."""

import json

from podgen.runtime.evaluation.request_payload import request_payload
from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response
from tests.reading_audit_cases import report
from tests.research_material_provider import ResearchProvider


class UnresolvedProvider(ResearchProvider):
    allow_finish = False

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        if self.allow_finish or stage not in ("fact-review-1", "fact-review-2"):
            return reply
        data = request_payload(dict(body, input=[next(x for x in body["input"] if x.get("role") == "user")]))
        script = dict(
            utterances=[{k: v for k, v in x.items() if k != "index"} for x in data["script"]["utterances"]]
        )
        review = report(
            script,
            fact=True,
            context=data["audit_context"],
            required=True,
            source_id="H1",
            source_review="previous",
            still_open=True,
        )
        envelope = json.loads(reply.body)
        envelope["output"][0]["content"][0]["text"] = author_response(body, review)
        return WireReply(json.dumps(envelope).encode())
