"""Shared planning v9 test inputs and helpers."""

from copy import deepcopy

from tests.support.v5_role_wire import fixture


def selected(source=None):
    plan = deepcopy(source if source is not None else fixture()[2])
    plan["plan"]["working_answer"] = "MEANING_ACROSS_THE_EPISODE"
    plan["plan"]["ending"] = dict(
        last_moment="INITIAL_LAST_MOMENT",
        why_end_here="A particular stopping point, without another recap.",
        promises_to_close=[],
    )
    return plan
