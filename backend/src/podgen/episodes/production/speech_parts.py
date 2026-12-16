"""Lossless speech partitioning. All offsets address the approved spoken projection."""

import re
from bisect import bisect_right

from podgen.audio.synthesis import speech
from podgen.audio.synthesis.limits import UNRESTRICTED, ScriptLimits
from podgen.audio.synthesis.registry import adapter
from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.audio.contracts import Fragment

KEY = "audio_partition"
VERSION = "provider-speech-parts/1"
_SENTENCE = re.compile(r'[.!?…][»"\)\]]*\s+|\n+')


def limits_for(provider, version):
    if version is None:
        return UNRESTRICTED  # Saved episodes used only the operator's character limit.
    if version != VERSION:
        raise ContractError("unsupported_audio_partition")
    return adapter(provider).limits


def _spans(text, limit, limits):
    boundaries = [match.end() for match in _SENTENCE.finditer(text)]
    start = 0
    while start < len(text):
        end = limits.stop(text, start, limit)
        if end <= start:
            raise ContractError("speech_character_exceeds_request_limit")
        if end < len(text):
            last = bisect_right(boundaries, end)
            if last and boundaries[last - 1] > start:
                end = boundaries[last - 1]
            else:
                space = text.rfind(" ", start, end)
                if space > start:
                    end = space + 1
        yield start, end
        start = end


def partition(
    script,
    outcome_ref,
    limit,
    speaker_voices=None,
    *,
    speech_projection=None,
    limits: ScriptLimits = UNRESTRICTED,
):
    fragments, selections = [], []
    characters = units = 0

    def flush():
        nonlocal selections, characters, units
        if selections:
            fragments.append(
                Fragment(
                    fragment_id=f"part-{len(fragments) + 1:04d}",
                    outcome_ref=outcome_ref,
                    selections=selections,
                    speech_projection=speech_projection,
                    **(dict(speaker_voices=speaker_voices) if speaker_voices else {}),
                )
            )
            selections, characters, units = [], 0, 0

    for index, utterance in speech.spoken_rows(script, speech_projection):
        text = utterance["text"]
        cost = limits.units(text)
        # Keep a turn intact whenever it fits an empty part. Only a single
        # oversized turn needs splitting at a sentence, word or character.
        if characters + len(text) > limit or not limits.fits(units + cost, len(selections) + 1):
            flush()
        if len(text) <= limit and limits.fits(cost, 1):
            selections.append(dict(utterance_index=index, start_char=0, end_char=len(text)))
            characters += len(text)
            units += cost
            continue
        for start, end in _spans(text, limit, limits):
            selections.append(dict(utterance_index=index, start_char=start, end_char=end))
            characters = end - start
            units = limits.units(text[start:end])
            if end < len(text):
                flush()
    flush()
    return fragments
