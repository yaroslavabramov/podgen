"""Which requests of a run the line researcher answers; pinned at manifest creation."""

from podgen.domain.errors import ContractError

KEY = "supplemental_research"
# Open questions only: a question bound to script turns stays with hosted research.
OPEN_QUESTIONS = "line-research/1"
# Open questions and questions bound to script turns.
BOUND_QUESTIONS = "line-research/2"
VERSIONS = (OPEN_QUESTIONS, BOUND_QUESTIONS)
# Pinned by new production runs.
VERSION = BOUND_QUESTIONS


def validate(value):
    if value not in (None, *VERSIONS):
        raise ContractError("unsupported_supplemental_research")
    return value


def from_manifest(manifest):
    return validate((manifest or {}).get(KEY))


def answers(value, *, bound):
    """Whether this pinned researcher, rather than hosted research, executes the request."""
    return validate(value) == BOUND_QUESTIONS or value == OPEN_QUESTIONS and not bound
