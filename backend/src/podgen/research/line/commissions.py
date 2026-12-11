"""The researcher's task and bounds for one kind of request; None when hosted research answers it."""

from dataclasses import dataclass

from podgen.research.hosted.contracts import LineResearchProfile

from . import pinning
from .instructions import BOUND_INSTRUCTIONS, INSTRUCTIONS


@dataclass(frozen=True)
class Commission:
    instructions: str
    profile: LineResearchProfile


def commission(backend, *, bound):
    if not pinning.answers(backend, bound=bound):
        return None
    if bound:
        # One narrow question is settled or not in a single pass; a line gathers material over several.
        return Commission(BOUND_INSTRUCTIONS, LineResearchProfile(max_passes=1, max_usd=0.75))
    return Commission(INSTRUCTIONS, LineResearchProfile())
