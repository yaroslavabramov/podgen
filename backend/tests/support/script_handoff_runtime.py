"""Shared script handoff runtime test inputs and helpers."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response
from tests.support.editorial_independence import payload
from tests.support.independent_readings import ReadingProvider


class EditingProvider(ReadingProvider):
    def __init__(self):
        super().__init__(("revise", "keep"))
        self.original = None

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        if stage in ("draft", "revise-1"):
            self.requests.append(deepcopy(body))
            speakers = payload(body)["assignment"]["speakers"]
            script = dict(
                utterances=[
                    dict(
                        speaker=s["label"],
                        text="Тестовый рассказ. " * 20 if stage == "draft" else "Краткая тестовая редакция.",
                    )
                    for _ in range(60 if stage == "draft" else 1)
                    for s in speakers
                ]
            )
            if stage == "draft":
                self.original = script
            result = script
            if stage == "revise-1" and "revision_operation" in payload(body):
                frame = payload(body).get("editorial_frame", {})
                result = dict(
                    script=script,
                    composition=dict(
                        main_question=frame.get("main_question", "Тестовый вопрос."),
                        listener_promise=frame.get("listener_promise", "Тестовое обещание."),
                        route_summary="Краткая новая тестовая композиция.",
                        decisions=["Сократить повторения."],
                    ),
                )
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
                                content=[dict(type="output_text", text=author_response(body, result))],
                            )
                        ],
                        usage=dict(input_tokens=100, output_tokens=100),
                    ),
                    ensure_ascii=False,
                ).encode()
            )
        reply = super().submit(body, client_request_id=client_request_id)
        if stage == "reader-review" and body["text"]["format"]["name"] != "anchor_choices":
            envelope = json.loads(reply.body)
            content = envelope["output"][0]["content"][0]
            review = json.loads(content["text"])
            quote = payload(body)["script"]["utterances"][0]["text"][:25]
            review["strengths"] = [
                dict(
                    anchors=[dict(utterance_index=0, quote=quote)],
                    reason="Полезна связность рассказа, а не буквальное сохранение этого абзаца.",
                )
            ]
            review["findings"][0]["requested_change"] = (
                "Сократить повторяющийся обмен, сохранив понятную причинную связь."
            )
            review["revision_scope"]["scale"] = "whole_episode"
            content["text"] = json.dumps(review, ensure_ascii=False)
            return WireReply(json.dumps(envelope, ensure_ascii=False).encode())
        return reply
