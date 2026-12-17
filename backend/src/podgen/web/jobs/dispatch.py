"""Fence each new external request in the transaction publishing its native intent."""

from podgen.persistence.database import one

from . import ownership
from .transitions import JobStopped

OBSERVATIONS = frozenset(
    {
        "model_count",
        "model_retrieve",
        "research_count",
        "hosted_research_get",
        "hosted_research_cancel",
        "research_citation_redirect",
        "source_fetch",
        "source_extract",
    }
)


_EPISODE = {
    "model_submit",
    "hosted_research_submit",
    "line_research_submit",
    "exa_contents",
    "audio_submit",
    "audio_recognition",
}
_ALLOWED = {
    "run": _EPISODE,
    "resume": _EPISODE,
    "continue_budget": _EPISODE,
    "preview": {"model_submit", "audio_submit"},
    "repair": {"audio_localization", "audio_replacement"},
}


def admission(job, kind, identity):
    operation = job["operation"]
    if operation not in _ALLOWED:
        raise JobStopped("external_action_not_permitted")
    claim, params = ownership.claim(job, dispatch=True)
    if kind in OBSERVATIONS:
        return claim, "SELECT granted,live,paused FROM claim", params
    if kind == "line_research_unknown":
        raise JobStopped("research_outcome_unknown")
    if kind not in _ALLOWED[operation] or not isinstance(identity, str) or not 0 < len(identity) <= 512:
        raise JobStopped("unknown_external_action")
    if operation == "repair":
        from podgen.episodes.production.repair_delivery import permits

        if not permits(job["run_id"], kind, identity, job["payload"].get("repair_delivery")):
            raise JobStopped("repair_dispatch_not_authorized")
    decision = """SELECT granted, live, paused,
        (SELECT enabled FROM web_spend_control WHERE singleton FOR SHARE) AS enabled FROM claim"""
    return claim, decision, params


def checked(row):
    ownership.checked(row)
    if not row.get("enabled", True):
        raise JobStopped("new_spending_paused")


def authorize(tx, job, kind, identity):
    ctes, decision, params = admission(job, kind, identity)
    checked(one(tx, f"{ctes} {decision}", **params))


def checkpoint(job, kind, identity, write):
    ctes, decision, params = admission(job, kind, identity)
    rows = write(ctes, decision, params)
    # Replay or conflict rolls the statement back in the checkpoint writer.
    if rows and rows[0]["saved_revision"] is not None:
        checked(rows[0]["dispatch"])
    return rows
