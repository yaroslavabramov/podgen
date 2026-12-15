"""Shared episode material continuation test inputs and helpers."""

import json

from podgen.runtime.models.contracts import WireReply
from tests.episode_production_support import REPORT
from tests.hosted_research_support import response
from tests.research_material_provider import ResearchProvider
from tests.revision_providers import reply
from tests.source_acquisition_support import ARTICLE

QUESTION = dict(
    question="Which observation established the chronology?",
    why_needed="The connecting observation is missing.",
)


def completed(*, targeted=False):
    text = (
        json.dumps(
            dict(
                answer="The retained account.",
                limitations="",
                evidence=[
                    dict(
                        url="https://example.com/article", quote=ARTICLE[:80], relation="The original words."
                    )
                ],
            )
        )
        if targeted
        else REPORT
    )
    return response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=text)])])


class MaterialProvider(ResearchProvider):
    def __init__(self, stage):
        super().__init__()
        self.request_stage, self.requested = stage, False

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        if not self.requested and stage == self.request_stage and (stage != "fact-review" or turn > 0):
            self.requested = True
            if stage in ("draft", "revise-1"):
                self.requests.append(body)
                return reply(body, dict(material_request=QUESTION))
            raw = super().submit(body, client_request_id=client_request_id)
            value = json.loads(raw.body)
            text = value["output"][0]["content"][0]
            review = json.loads(text["text"])
            anchors = review["audit"]["claim_checks"][0]["anchors"]
            review["research_requests"] = [
                dict(QUESTION, anchors=anchors),
                dict(question="Which source dates the trial?", why_needed="Check the date.", anchors=anchors),
            ]
            text["text"] = json.dumps(review)
            return WireReply(json.dumps(value).encode())
        return super().submit(body, client_request_id=client_request_id)


class ToolHandoffProvider(ResearchProvider):
    def __init__(self):
        super().__init__()
        self.requested = set()

    def submit(self, body, *, client_request_id):
        stage = body["metadata"]["podgen_stage"]
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        if stage in ("plan", "fact-review") and turn == 1 and stage not in self.requested:
            self.requested.add(stage)
            self.requests.append(body)
            args = dict(question=f"Question for {stage}?", reason="Missing a dated observation.")
            definition = next(t for t in body["tools"] if t.get("name") == "request_research")
            if "anchors" in definition["parameters"]["properties"]:
                from podgen.runtime.evaluation.request_payload import request_payload

                script = request_payload(
                    dict(body, input=[item for item in body["input"] if item.get("role") == "user"])
                )["script"]
                args["anchors"] = [dict(utterance_index=0, quote=script["utterances"][0]["text"])]
            return WireReply(
                json.dumps(
                    dict(
                        id=f"resp_{stage}_handoff",
                        status="completed",
                        model=body["model"],
                        metadata=body["metadata"],
                        output=[
                            dict(
                                type="function_call",
                                status="completed",
                                name="request_research",
                                call_id=f"{stage}_question",
                                arguments=json.dumps(args),
                            )
                        ],
                        usage=dict(input_tokens=100, output_tokens=100),
                    )
                ).encode()
            )
        return super().submit(body, client_request_id=client_request_id)


class LineModel:
    """Open the retained article. Only the evidence task returns a quote."""

    def __init__(self):
        self.bodies = []

    def create(self, body):
        self.bodies.append(body)
        n = len(self.bodies)
        usage = dict(input_tokens=1000, output_tokens=100, input_tokens_details=dict(cached_tokens=0))
        if "previous_response_id" not in body:
            call = dict(
                type="function_call",
                call_id="read-article",
                name="read_url",
                arguments=json.dumps(dict(url="https://example.com/article", start=0)),
            )
            return dict(id="line_1", status="completed", output=[call], usage=usage)
        found = [
            dict(
                title="The chronology",
                what="The document explains the chronology.",
                significance="It fills the act.",
                url="https://example.com/article",
                quote=ARTICLE[:60],
            )
        ]
        from podgen.research.line.instructions import SYNTHESIS_INSTRUCTIONS

        if body["instructions"] == SYNTHESIS_INSTRUCTIONS:
            del found[0]["quote"]
        text = json.dumps(dict(findings=found, leads=[]))
        message = dict(type="message", content=[dict(type="output_text", text=text)])
        return dict(id=f"line_{n}", status="completed", output=[message], usage=usage)
