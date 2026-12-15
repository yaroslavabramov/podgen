"""Shared revision verification runtime test inputs and helpers."""

import json

from podgen.runtime.models.contracts import WireReply
from tests.support.editorial_independence import payload
from tests.support.independent_readings import ReadingProvider


class CheckingProvider(ReadingProvider):
    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        if not stage.startswith(("reader-review", "fact-review")):
            return reply
        current = payload(body)
        envelope = json.loads(reply.body)
        content = envelope["output"][0]["content"][0]
        review = json.loads(content["text"])
        if stage.startswith("fact-review"):
            if "SourcedFactFinding" in body["text"]["format"]["schema"].get("$defs", {}):
                for finding in review["findings"]:
                    finding["source_read_ids"] = []
            content["text"] = json.dumps(review, ensure_ascii=False)
            return WireReply(json.dumps(envelope, ensure_ascii=False).encode())
        if "revision_check" in current:
            review.update(
                reading_mode="informed",
                effect_on_episode="Проверенное завершение изменило ход рассказа.",
                assignment_results=[
                    dict(
                        assignment_id=assignment["id"],
                        outcome="solved_differently",
                        judgment="Перепись дала слушателю переход в текущем тексте.",
                        followup_finding=None,
                    )
                    for assignment in current["revision_check"]["assignments"]
                ],
            )
        if stage == "reader-review":
            scope = review["revision_scope"]
            old = current["script"]["utterances"]
            scope.update(
                scale="sequence",
                sequence_ranges=[
                    dict(
                        reason="Перестроить начало.",
                        anchors=[dict(utterance_index=i, quote=old[i]["text"]) for i in (0, 1)],
                    )
                ],
            )
        elif stage == "reader-review-1":
            review["revision_scope"]["scale"] = "whole_episode"
        content["text"] = json.dumps(review, ensure_ascii=False)
        return WireReply(json.dumps(envelope, ensure_ascii=False).encode())
