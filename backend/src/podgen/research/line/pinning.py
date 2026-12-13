"""Which requests of a run the line researcher answers; pinned at manifest creation."""

from podgen.domain.errors import ContractError
from podgen.research.hosted.contracts import SEARCH_FIRST

KEY = "supplemental_research"
# Open questions only: a question bound to script turns stays with hosted research.
OPEN_QUESTIONS = "line-research/1"
# Open questions and questions bound to script turns.
BOUND_QUESTIONS = "line-research/2"
BATCH_READS = "line-research/3"
VERSIONS = (OPEN_QUESTIONS, BOUND_QUESTIONS, BATCH_READS, SEARCH_FIRST)
# Pinned by new production runs.
VERSION = BATCH_READS


def validate(value):
    if value not in (None, *VERSIONS):
        raise ContractError("unsupported_supplemental_research")
    return value


def from_manifest(manifest):
    return validate((manifest or {}).get(KEY))


def answers(value, *, bound):
    """Whether this pinned researcher, rather than hosted research, executes the request."""
    if validate(value) == OPEN_QUESTIONS:
        return not bound
    return value in (BOUND_QUESTIONS, BATCH_READS, SEARCH_FIRST)
