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


def admission(job, kind, identity, limits):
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
    maximum = limits.max_dispatches.get(kind, 0) if limits else 0
    if operation == "preview" and kind == "audio_submit":
        maximum = min(1, maximum)
    # Job ownership serializes work on one target. A unique request identity
    # also prevents replay after a lost commit or a second delivery.
    ctes = (
        claim
        + """, gate AS MATERIALIZED (
            SELECT enabled FROM web_spend_control
            WHERE singleton AND EXISTS(SELECT FROM claim WHERE live AND NOT paused) FOR SHARE
        ), issued AS (
            INSERT INTO web_generation_requests(project_id,target_id,job_id,action,physical_id)
            SELECT :p,:target,:job,:kind,:identity FROM gate
            WHERE enabled AND (SELECT count(*) FROM web_generation_requests
                WHERE project_id=:p AND target_id=:target AND action=:kind) < :maximum
            ON CONFLICT DO NOTHING RETURNING 1
        )
    """
    )
    decision = """SELECT granted,live,paused,(SELECT enabled FROM gate) AS enabled,
        EXISTS(SELECT FROM issued) AS issued FROM claim"""
    return (
        ctes,
        decision,
        dict(
            **params,
            target=job.get("run_id") or job.get("audition_id"),
            job=job.get("command_id") or job.get("audition_id"),
            kind=kind,
            identity=identity,
            maximum=maximum,
        ),
    )


def checked(row):
    ownership.checked(row)
    if "enabled" not in row:
        return
    if not row["enabled"]:
        raise JobStopped("new_spending_paused")
    if not row["issued"]:
        raise JobStopped("provider_allowance_exceeded")


def authorize(tx, job, kind, identity, limits):
    ctes, decision, params = admission(job, kind, identity, limits)
    checked(one(tx, f"{ctes} {decision}", **params))


def checkpoint(job, limits, kind, identity, write):
    ctes, decision, params = admission(job, kind, identity, limits)
    rows = write(ctes, decision, params)
    # Replay or conflict rolls the statement back in the checkpoint writer.
    if rows and rows[0]["saved_revision"] is not None:
        checked(rows[0]["dispatch"])
    return rows
