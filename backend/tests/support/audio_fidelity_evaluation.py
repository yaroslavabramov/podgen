"""Shared audio fidelity evaluation test inputs and helpers."""

import json
from uuid import uuid4

from podgen.audio.fidelity.tokens import tokens
from podgen.audio.http import HttpReceipt
from podgen.runtime.recording.attempts import execute
from podgen.runtime.recording.attempts import prefix as sample_prefix
from podgen.runtime.recording.fidelity.contracts import FidelityConfigV2
from tests.support.audio_evaluation import Transport as SpeechTransport
from tests.support.audio_evaluation import fixture


def setup(monkeypatch):
    journal, comparison, manifest, cell = fixture(monkeypatch)
    execute(journal, manifest, cell, comparison, SpeechTransport())
    source = journal.records[str(cell["source_ref"]["record_id"])]
    source["source_script_ref"] = journal.ref("script").model_dump(mode="json")
    key = sample_prefix(cell["cell_id"], 1)
    config = FidelityConfigV2(
        audit_id=uuid4(),
        comparison_run_id=journal.run_id,
        subject=dict(kind="comparison_result", ref=journal.ref(key + ":result")),
        reservation_usd="0.02",
        price=dict(
            usd_per_audio_minute="0.01",
            source_url="https://example.org/fixture-price",
            checked_at="2026-11-12",
        ),
    )
    monkeypatch.setenv("FISH_API_KEY", "fixture-secret")
    return journal, config


class ASR:
    def __init__(self, response=None, lost=False):
        self.calls, self.response, self.lost = [], response, lost

    def submit(self, request, body, credential):
        self.calls.append((request, body))
        if self.lost:
            raise RuntimeError("unknown delivery")
        if self.response:
            return self.response
        text = "Точное русское произношение. Лишние слова."
        return HttpReceipt(
            200,
            {"content-type": "application/json"},
            json.dumps(
                dict(
                    text=text,
                    duration=5,
                    segments=[
                        dict(text=t["text"], start=i * 0.5, end=i * 0.5 + 0.4)
                        for i, t in enumerate(tokens(text))
                    ],
                    request_id="fixture-request",
                )
            ).encode(),
            20,
        )
