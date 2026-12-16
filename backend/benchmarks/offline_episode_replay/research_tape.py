"""Retained research responses, consumed only by their recorded operations."""

import json
from pathlib import Path

from podgen.research.hosted.transport import Response


class ResearchTape:
    def __init__(self, root: Path, *, admitted: bool):
        self.root = root
        self.admitted = admitted
        self.request = json.loads((root / "request.json").read_bytes())
        self.count = len(list(root.glob("exchange-*")))
        if not self.count:
            raise AssertionError("Research exchanges missing")
        self.calls = 0

    def consume(self, request, operation, job_id):
        if self.admitted or self.calls >= self.count:
            raise AssertionError("Unexpected research dispatch")
        folder = self.root / f"exchange-{self.calls + 1}"
        intent = json.loads((folder / "intent.json").read_bytes())
        if request != self.request or (operation, job_id) != (intent["operation"], intent["provider_job_id"]):
            raise AssertionError(f"Research request changed at exchange {self.calls + 1}")
        receipt = json.loads((folder / "receipt.json").read_bytes())
        response = Response(
            receipt["status_code"],
            receipt["headers"],
            (folder / "response.bin").read_bytes(),
            receipt["complete"],
            receipt["error"],
        )
        self.calls += 1
        return response

    def submit(self, prepared, credential):
        return self.consume(prepared, "submit", None)

    def get(self, prepared, job_id, credential):
        return self.consume(prepared, "get", job_id)

    def verify(self):
        if self.calls != (0 if self.admitted else self.count):
            raise AssertionError("Research dispatch count changed")


def compare_research(original: Path, replay: Path) -> int:
    """Check persisted exchanges too, including research completed before admission."""
    expected = ResearchTape(original, admitted=False)
    request = json.loads((replay / "request.json").read_bytes())
    if len(list(replay.glob("exchange-*"))) != expected.count:
        raise AssertionError("Research archive exchange count changed")
    for i in range(1, expected.count + 1):
        folder = replay / f"exchange-{i}"
        intent = json.loads((folder / "intent.json").read_bytes())
        response = expected.consume(request, intent["operation"], intent["provider_job_id"])
        receipt = json.loads((folder / "receipt.json").read_bytes())
        if response.body != (folder / "response.bin").read_bytes() or any(
            getattr(response, key) != receipt[key] for key in ("status_code", "headers", "complete", "error")
        ):
            raise AssertionError(f"Research receipt changed at exchange {i}")
    expected.verify()
    return expected.count
