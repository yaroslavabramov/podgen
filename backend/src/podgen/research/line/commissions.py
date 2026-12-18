"""The researcher's task and bounds for one kind of request; None when hosted research answers it."""

from dataclasses import dataclass

from podgen.research.hosted.contracts import ExaProfile, LineResearchProfile

from .instructions import BOUND_INSTRUCTIONS
from .pinning import validate


@dataclass(frozen=True)
class Commission:
    instructions: str
    profile: LineResearchProfile | ExaProfile


def commission(backend, *, bound):
    if validate(backend) is None:
        return None
    if bound:
        return Commission(BOUND_INSTRUCTIONS, LineResearchProfile(max_passes=1, max_usd=0.75))
    from podgen.research.hosted.exa_request import INSTRUCTIONS as EXA_INSTRUCTIONS

    return Commission(EXA_INSTRUCTIONS, ExaProfile())
