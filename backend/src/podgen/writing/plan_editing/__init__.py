"""Plan editorial stages: each candidate gets an ordinary review and an independent qualification reading.

Qualification observations go to the planner directly. A final local polish may follow
when only qualification work remains.
"""

# The format of the combined editorial decision saved for each candidate.
DECISION = "plan-editorial/2"
SUFFIXES = ("", "-revised", "-polished")
ORDINARY = tuple("plan-review" + suffix for suffix in SUFFIXES)
BLIND = tuple("plan-qualifications" + suffix for suffix in SUFFIXES)
POLISH = "plan-polish"
DEDICATED = (*BLIND, POLISH)
CANDIDATES = ("plan", "plan-revise", POLISH)


def stages(*, continuation=False):
    rounds = list(zip(CANDIDATES, ORDINARY, BLIND, strict=True))
    if continuation:
        rounds = rounds[1:]
    return tuple(stage for group in rounds for stage in group)


def role(stage):
    if stage in (*BLIND, *ORDINARY):
        return "plan-review"
    if stage == POLISH:
        return "plan-revise"
    return stage


def contains_prose(pointer):
    return pointer.startswith(("/plan/", "/editorial_notes/"))
