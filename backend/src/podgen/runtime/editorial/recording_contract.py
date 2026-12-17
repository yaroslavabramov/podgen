"""Pinned recording protocol and the prompts required to prepare a conversation."""

from podgen.writing.recording import END, LISTENER, SILENT, TELLER
from podgen.writing.recording_opening import OPENING_ROLE, opening_format

KEY = "conversation_recording"
# Earlier recordings start directly with a storyteller turn.
LEGACY_WIRE = dict(version="recorded-turns/1", end=END, silent=SILENT)
PRIVATE_BRIEF_WIRE = dict(version="recorded-turns/2", end=END, silent=SILENT)
TELLER_OPENING_WIRE = dict(version="recorded-turns/3", end=END, silent=SILENT)
PER_ROLE_CUE_WIRE = dict(version="recorded-turns/4", end=END, silent=SILENT)
WIRE = dict(version="recorded-turns/5", end=END, silent=SILENT)


def prompt_roles():
    """Pin exactly the roles the active recording format can call."""
    return TELLER, LISTENER, OPENING_ROLE


def pin(spec, prompt_refs):
    return dict(
        spec=spec.model_dump(mode="json"),
        prompt_refs=prompt_refs,
        wire=dict(WIRE),
        opening_format=opening_format(spec.hosts),
    )
