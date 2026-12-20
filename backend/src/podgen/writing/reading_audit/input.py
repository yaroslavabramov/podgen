"""Reading-audit context attached to a reader or fact-check request."""

from copy import deepcopy


def initial_context(*, fact):
    value = dict(
        phase="first",
        assignments=[],
        previous_decisions=[],
        previous_coverage=[],
        previous_recommendation=None,
        previous_overall_judgment=None,
        revision_operation=None,
        previous_script_in_order=[],
    )
    if fact:
        value["previous_evidence"] = []
    return value


def attach(payload, context):
    # The validator also needs the empty history on a first reading. The reader does not.
    payload["audit_context"] = dict(phase="first") if context["phase"] == "first" else deepcopy(context)
    return payload
