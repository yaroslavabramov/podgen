"""Shared source tool recovery test inputs and helpers."""

import json

import httpx2

from podgen.writing.projections import CONTRACT
from tests.support.source_tool_runtime import call, final, setup


class Server:
    def __init__(self, mode):
        self.mode, self.sent = mode, []
        self.failed = False

    def __call__(self, request):
        body = json.loads(request.content)
        self.sent.append(body)
        turn = int(body["metadata"]["podgen_source_turn"])
        if turn == 1 and not self.failed and self.mode != "budget":
            self.failed = True
            if self.mode == "unknown":
                raise httpx2.ReadTimeout("lost acknowledgement", request=request)
            return httpx2.Response(429, json={"error": {"code": "credit_balance_exhausted"}})
        return httpx2.Response(
            200,
            json=dict(
                id=f"resp_{len(self.sent)}",
                model=body["model"],
                metadata=body["metadata"],
                status="completed",
                output=[call(turn + 1)] if turn < 2 else [final()],
                usage=dict(input_tokens=350 if turn == 1 else 100, output_tokens=10),
            ),
        )


def prepare(monkeypatch, mode):
    journal, profile, limits, corpus = setup(monkeypatch)
    if mode == "budget":
        journal.snapshot.update(input_contract=CONTRACT)
        journal.records[journal.root["request_record_id"]]["context"] = {"role_input_contract": CONTRACT}
    server = Server(mode)

    from podgen.runtime.editorial import accounting

    def size(body, prefix=None):
        tokens = 350 if len(body["input"]) == 3 else 100
        return accounting.InputSize(tokens, tokens)

    monkeypatch.setattr(accounting, "input_size", size)
    return journal, profile, limits, corpus, server, server


def invoke(gateway, row, profile, limits, totals=None):
    return gateway.invoke(
        row.copy(), profile, limits=limits, totals=totals or dict(input=0, output=0), guard=lambda: None
    )


def retry_refused(journal, row):
    from podgen.runtime.editorial.attempts import failed_request, prepare_retry

    return prepare_retry(journal, row, failed_request(journal, row), "technical_retry")
