"""Shared required recheck runtime test inputs and helpers."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from tests.support.editorial_independence import payload
from tests.support.revision_verification_runtime import CheckingProvider


def contradict(review, script):
    result = deepcopy(review)
    result.update(
        recommendation="keep",
        revision_scope=dict(scale="none", reason="Erroneous approval.", anchors=[], dependent_passages=[]),
        findings=[
            dict(
                anchors=[dict(utterance_index=0, quote=script["utterances"][0]["text"])],
                dimension="transition",
                priority="optional",
                observation="The required connection remains missing.",
                requested_change="Complete the assigned connection.",
                preserve=[],
            )
        ],
    )
    result["assignment_results"][0].update(outcome="still_open", followup_finding=0)
    return result


class RequiredTaskProvider(CheckingProvider):
    def __init__(self, invalid):
        super().__init__(("revise", "keep"))
        self.invalid = invalid

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        if body["metadata"]["podgen_stage"] != "reader-review-1":
            return reply
        envelope = json.loads(reply.body)
        content = envelope["output"][0]["content"][0]
        review = json.loads(content["text"])
        review["revision_scope"] = dict(
            scale="none", reason="No required repairs.", anchors=[], dependent_passages=[]
        )
        if self.invalid:
            review = contradict(review, payload(body)["script"])
        content["text"] = json.dumps(review, ensure_ascii=False)
        return WireReply(json.dumps(envelope, ensure_ascii=False).encode())
