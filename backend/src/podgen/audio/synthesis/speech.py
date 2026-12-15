"""Spoken dialogue view. Editorial text and utterance IDs remain bound to the approved script."""

import re
from typing import Literal

from podgen.domain.errors import ContractError

KEY = "speech_projection"
DIALOGUE = "dialogue-speech/1"
Projection = Literal["dialogue-speech/1"]

# A freestanding, italic parenthetical is a performance cue. Match the notation, never its language.
_CUE = re.compile(r"(?<!\S)\*\([^*\r\n]+\)\*(?=\s|$)[ \t]*")


def pin(hosts):
    return {KEY: DIALOGUE} if hosts else {}


def spoken_text(text: str, projection: Projection | None) -> str:
    if projection is None:
        return text
    if projection != DIALOGUE:
        raise ContractError("unsupported_speech_projection")
    spoken, removed = _CUE.subn("", text)
    return spoken.strip() if removed else text


def spoken_rows(script, projection):
    """Keep original indices for provenance. Character offsets address the spoken view."""
    found = False
    for index, row in enumerate(script["utterances"]):
        text = spoken_text(row["text"], projection)
        if not text and row["text"]:
            continue  # A cue by itself contains no speech for the provider.
        if not text:
            raise ContractError("episode_audio_empty_utterance")
        found = True
        yield index, dict(row, text=text)
    if not found:
        raise ContractError("episode_audio_no_spoken_words")
