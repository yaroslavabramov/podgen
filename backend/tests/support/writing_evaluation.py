"""Shared writing evaluation test inputs and helpers."""

import json

from podgen.runtime.models.contracts import ProviderFault, WireReply


class FakeProvider:
    def __init__(self, *, fault=None, count=100):
        self.fault, self.tokens = fault, count
        self.requests = []
        self.retrieves = []
        self.on_submit = None
        self.last = None
        self.repair_choice = "valid"

    def submit(self, body, *, client_request_id):
        self.requests.append(body)
        if self.on_submit:
            self.on_submit()
        if self.fault == "timeout":
            raise ProviderFault("provider_transport_outcome_unknown", ambiguous=True)
        if self.fault == "429":
            raise ProviderFault("provider_http_429", reply=WireReply(b'{"error":{"code":"rate_limit"}}', 429))
        payload = json.loads(body["input"][0]["content"][0]["text"])
        labels = payload["author_materials"]["speaker_labels"]
        stage = payload["stage"]
        output = {
            "utterances": [dict(speaker=s, text=f"СИНТЕТИЧЕСКИЙ полный текст {stage} {s} 🛰️е́") for s in labels]
        }
        if stage == "review":
            output = dict(
                reading_mode="informed",
                listener_answer="СИНТЕТИЧЕСКИЙ ответ",
                important_limits=[],
                strengths=[],
                findings=[],
                research_requests=[],
                duration_note="СИНТЕТИЧЕСКИЙ тест; длительность не измерена.",
                recommendation="revise",
            )
            if self.fault == "anchor":
                output["strengths"] = [
                    dict(
                        anchors=[dict(utterance_index=999, quote="нет такой цитаты")],
                        reason="SYNTHETIC invalid anchor",
                    )
                ]
        if body["text"]["format"]["name"] == "anchor_choices":
            repair = json.loads(body["input"][-1]["content"][0]["text"])
            selector = repair["selectors"][0]["selector_id"]
            if self.repair_choice == "null":
                selector = None
            elif self.repair_choice == "unknown":
                selector = "invented-selector"
            output = dict(
                choices=[
                    dict(anchor_id=a["anchor_id"], selector_id=selector) for a in repair["invalid_anchors"]
                ]
            )
        response = dict(
            id="resp_" + stage,
            status="completed",
            model=body["model"],
            metadata=body["metadata"],
            output=[
                dict(
                    type="message",
                    role="assistant",
                    content=[dict(type="output_text", text=json.dumps(output, ensure_ascii=False))],
                )
            ],
            usage=dict(input_tokens=self.tokens, output_tokens=123),
        )
        if self.fault == "incomplete":
            response["status"] = "incomplete"
            response["incomplete_details"] = {"reason": "max_output_tokens"}
        if self.fault == "refusal":
            response["output"][0]["content"] = [dict(type="refusal", refusal="SYNTHETIC refusal")]
        if self.fault == "model":
            response["model"] = "not-the-pinned-model"
        if self.fault == "metadata":
            response["metadata"] = {}
        if self.fault == "nested-output":
            response["output"] = [None]
        if self.fault == "nested-content":
            response["output"][0]["content"] = None
        if self.fault == "invalid-json":
            response["output"][0]["content"][0]["text"] = "{broken json"
        if self.fault == "poll-id":
            response["status"] = "in_progress"
        self.last = response
        return WireReply(json.dumps(response, ensure_ascii=False).encode())

    def retrieve(self, response_id):
        self.retrieves.append(response_id)
        response = self.last | {"id": "resp_another_operation", "status": "completed"}
        return WireReply(json.dumps(response, ensure_ascii=False).encode())
