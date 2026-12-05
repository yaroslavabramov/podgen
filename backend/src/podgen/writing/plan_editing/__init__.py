"""Pinned plan editorial stages. Historical commands omit the policy."""

KEY = "plan_editorial_policy"
VERSION = "plan-editorial/1"
SUFFIXES = ("", "-revised", "-polished")
ORDINARY = tuple("plan-review" + suffix for suffix in SUFFIXES)
BLIND = tuple("plan-qualifications" + suffix for suffix in SUFFIXES)
JUDGMENT = tuple("plan-judgment" + suffix for suffix in SUFFIXES)
POLISH = "plan-polish"
DEDICATED = (*BLIND, *JUDGMENT, POLISH)
CANDIDATES = ("plan", "plan-revise", POLISH)


def stages(*, continuation=False):
    rounds = list(zip(CANDIDATES, ORDINARY, BLIND, JUDGMENT, strict=True))
    if continuation:
        rounds = rounds[1:]
    return tuple(stage for group in rounds for stage in group)


def role(stage):
    if stage in (*BLIND, *JUDGMENT, *ORDINARY):
        return "plan-review"
    if stage == POLISH:
        return "plan-revise"
    return stage


def contains_prose(pointer):
    return pointer.startswith(("/plan/", "/editorial_notes/"))
