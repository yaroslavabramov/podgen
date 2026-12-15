"""Shared exa production test inputs and helpers."""

import json

from podgen.research.hosted.transport import Response
from tests.source_acquisition_support import ARTICLE

MAIN = "https://example.com/article"


EXTRA = "https://example.org/clock"


def reply(**value):
    return Response(200, {}, json.dumps(value).encode())


class Exa:
    def __init__(self):
        self.calls = []

    def contents(self, body):
        self.calls.append(("contents", body["urls"]))
        return reply(
            results=[dict(url=url, title="Article", text=ARTICLE) for url in body["urls"]],
            costDollars=dict(total=0.001 * len(body["urls"])),
        )

    def submit(self, request, credential):
        assert credential == "fixture"
        body = request["body"]
        self.calls.append(("submit", body["effort"]))
        assert "Question for plan?" in body["query"] and "source_mode" not in body["query"]
        assert "quote" not in json.dumps(body["outputSchema"])
        return reply(id="agent_run_1", object="agent_run", status="queued")

    def get(self, request, job_id, credential):
        assert credential == "fixture" and job_id == "agent_run_1"
        self.calls.append(("get", job_id))
        return reply(
            id=job_id,
            object="agent_run",
            status="completed",
            request=request["body"],
            output=dict(
                structured=dict(
                    findings=[
                        dict(
                            title="A new case",
                            what="A dated record.",
                            significance="Explains the mechanism.",
                            url=EXTRA,
                        ),
                        dict(
                            title="Comparison",
                            what="The earlier date.",
                            significance="Compares two dates.",
                            url=MAIN,
                        ),
                    ],
                    leads=[],
                )
            ),
            costDollars=dict(total=0.025),
            usage={"searches": 2},
        )
