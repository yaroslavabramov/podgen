"""The researcher's task and bounds for one kind of request; None when hosted research answers it."""

from dataclasses import dataclass

from podgen.research.hosted.contracts import LINE_SYNTHESIS, ExaProfile, LineResearchProfile

from . import pinning
from .instructions import BOUND_INSTRUCTIONS, INSTRUCTIONS, SYNTHESIS_INSTRUCTIONS


@dataclass(frozen=True)
class Commission:
    instructions: str
    profile: LineResearchProfile | ExaProfile


def commission(backend, *, bound):
    if not pinning.answers(backend, bound=bound):
        return None
    if bound:
        return Commission(BOUND_INSTRUCTIONS, LineResearchProfile(max_passes=1, max_usd=0.75))
    if backend == pinning.EXA:
        from podgen.research.hosted.exa_request import INSTRUCTIONS as EXA_INSTRUCTIONS

        return Commission(EXA_INSTRUCTIONS, ExaProfile())
    if backend == pinning.SYNTHESIS:
        # One investigation can search and read repeatedly. Its length in findings is no reason
        # to commission an independent investigation after the model gives its answer.
        return Commission(SYNTHESIS_INSTRUCTIONS, LineResearchProfile(version=LINE_SYNTHESIS, max_passes=1))
    return Commission(INSTRUCTIONS, LineResearchProfile())
