"""Resume the first unfinished stage from the same snapshot used for the run budget."""

from itertools import groupby
from operator import itemgetter

from podgen.domain.technical_recovery_policy import KIND, MAX_STAGE_REPLACEMENTS, STATES, VERSION
from podgen.runtime.models.reader_transport import temporary_background
from podgen.runtime.models.reconciliation import retrieve

from .contracts import RunFailure
from .retry import failed_request, prepare_retry


def _recover(journal, rows, gateway, load_profile, guard):
    from .model_turns import TurnJournal

    target = rows[-1]
    request = failed_request(journal, target)
    reason = request.get("failure_code")
    if request["status"] in ("submitting", "waiting"):
        if not request.get("provider_response_id"):
            return None
    elif reason not in {
        "schema_refusal",
        "submission_acknowledgement_unknown",
        "response_not_retrievable",
        "provider_malformed_response",
        "provider_response_id_missing",
    }:
        return None

    guard()
    metadata = {}
    if reason == "schema_refusal":
        from podgen.runtime.models.messages_tool_policy import KEY
        from podgen.runtime.models.messages_tool_policy import VERSION as TOOL_POLICY

        metadata[KEY] = TOOL_POLICY
    else:
        physical = "turn_index" in request
        source = gateway
        if physical:
            view = TurnJournal(journal, target, request["turn_index"])
            source = type(gateway)(
                view, gateway.provider_factory, sleep=gateway.sleep, poll_seconds=gateway.poll_seconds
            )
        profile = load_profile(journal.request_record(target)["context"]["profile_ref"], target["stage"])
        if retrieve(source, request, profile, guard=guard, full_response=physical):
            journal.event(
                target,
                "technical_reconciliation_completed",
                data=dict(policy=VERSION, previous_status=target["status"]),
            )
            return journal.transition(target, "tool_running" if physical else "response_completed")
        if temporary_background(journal.request(request)):
            raise RunFailure(
                "response_not_retrievable"
                if request.get("provider_response_id")
                else "submission_acknowledgement_unknown",
                run_id=target["run_id"],
                invocation_id=target["invocation_id"],
            )
    if sum(row["attempt_kind"] == KIND for row in rows) >= MAX_STAGE_REPLACEMENTS:
        raise RunFailure(
            "technical_recovery_limit_exhausted",
            run_id=target["run_id"],
            invocation_id=target["invocation_id"],
        )
    return prepare_retry(journal, target, request, KIND, metadata=metadata)


def resume_current(journal, command, *, gateway, load_profile, guard, attempts):
    from .local_readmission import authorize as readmit
    from .local_readmission import readmissible_access_refusal

    for _, group in groupby(attempts, key=itemgetter("stage")):
        rows = list(group)
        current = rows[-1]
        if current["status"] == "completed":
            continue
        if readmissible_access_refusal(current):
            return readmit(journal, command, current["invocation_id"], guard=guard)
        if current["status"] not in STATES:
            return None
        try:
            return _recover(journal, rows, gateway, load_profile, guard)
        except RunFailure as error:
            if error.code == "source_tool_retry_not_eligible":
                return None
            raise
    return None
