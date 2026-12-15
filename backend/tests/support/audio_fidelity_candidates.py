"""Shared audio fidelity candidates test inputs and helpers."""

from uuid import uuid4

from podgen.audio.fidelity.candidates import generate
from podgen.audio.fidelity.tokens import tokens
from podgen.audio.recognition.contracts import Recognition


def recognition(text, segments=None, duration=5):
    return Recognition.model_validate(
        dict(
            text=text,
            duration=duration,
            segments=segments
            if segments is not None
            else [dict(text=t["text"], start=i * 0.4, end=i * 0.4 + 0.3) for i, t in enumerate(tokens(text))],
            request_id="test-asr",
        )
    )


def report(expected, recognized, **kwargs):
    return generate(
        uuid4(),
        [dict(utterance_id=str(uuid4()), speaker="HOST", text=expected)],
        recognized,
        24000,
        120000,
        **kwargs,
    )
