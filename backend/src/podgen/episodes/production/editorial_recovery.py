"""Explicit operator admission of the existing bounded native editorial continuation.

The episode lease owns admission. An immutable evaluator authorization and the
new current writing command commit together; no model/provider is called here.
The native continuation still validates its source, costs and three-pass limit.
"""

from copy import deepcopy
from uuid import UUID, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.runtime_records import append_runtime
from podgen.runtime.evaluation.contracts import command_payload
from podgen.runtime.evaluation.editorial_continuation.source import (
    MAX_REVISIONS,
    MAX_WITH_TERMINAL_CUT,
    build_command,
)
from podgen.runtime.evaluation.episode_editorial_policy import KEY as EPISODE_POLICY
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import outcome_ref

KEY = "editorial_continuation_run_id"
AUTHORIZATION = "episode-editorial-continuation/1"
TERMINAL_KEY = "editorial_terminal_cut_run_id"
TERMINAL_AUTHORIZATION = "episode-editorial-terminal-cut/1"


def revision_allowance(progress):
    if progress.get(TERMINAL_KEY):
        return MAX_WITH_TERMINAL_CUT
    return MAX_REVISIONS if progress.get(KEY) or progress.get("final_local_repair_run_id") else 2


def authorize(
    journal, *, expected_revision, reason, additional_input, additional_output=0, terminal_cut=False
):
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 10000:
        raise ContractError("editorial_continuation_reason_required")
    key, authorization, reference_key = (
        (TERMINAL_KEY, TERMINAL_AUTHORIZATION, "editorial_terminal_cut_authorization")
        if terminal_cut
        else (KEY, AUTHORIZATION, "editorial_continuation_authorization")
    )
    with journal.lock():
        row = journal.read()
        current_progress = row["progress"]
        if EPISODE_POLICY in current_progress:
            raise Conflict("episode_editorial_continuation_not_available")
        writing = EvaluationJournal(journal.repo, journal.project)
        existing = current_progress.get(key)
        if existing:
            ref = RuntimeRef.model_validate(current_progress[reference_key])
            grant = journal.repo.get_runtime(journal.project, ref)
            if (
                grant["contract"] != authorization
                or grant["episode_run_id"] != str(journal.run_id)
                or grant["continuation_run_id"] != existing
                or ref.record_id != uuid5(UUID(existing), authorization)
                or grant["actor_id"] != str(journal.repo.actor_id)
                or grant["reason"] != reason
                or grant["additional_input"] != additional_input
                or grant["additional_output"] != additional_output
            ):
                raise Conflict("episode_editorial_authorization_changed")
            return row
        if row["revision"] != expected_revision:
            raise Conflict("episode_changed_reload_before_action")
        eligible = (
            row["status"] in ("paused", "needs_attention")
            and current_progress.get("revisions_used") == MAX_REVISIONS
            if terminal_cut
            else row["status"] == "needs_attention"
            and current_progress.get("error_code") == "independent_review_revision_limit_exhausted"
        )
        if row["phase"] != "writing" or not eligible:
            raise Conflict("episode_editorial_continuation_not_eligible")
        parent = UUID(current_progress["writing_run_id"])
        repair = build_command(
            writing,
            parent,
            additional_input=additional_input,
            additional_output=additional_output,
            final_cut=terminal_cut,
        )
        if (
            repair.project_id != journal.project
            or repair.actor_id != journal.repo.actor_id
            or repair.case_id != str(journal.run_id)
            or repair.author_ref.model_dump(mode="json") != current_progress["materials_ref"]
        ):
            raise Conflict("episode_editorial_source_mismatch")
        ref = RuntimeRef(record_kind="tool_execution", record_id=uuid5(repair.run_id, authorization))
        grant = dict(
            contract=authorization,
            episode_run_id=str(journal.run_id),
            actor_id=str(journal.repo.actor_id),
            parent_run_id=str(parent),
            continuation_run_id=str(repair.run_id),
            source_outcome_ref=outcome_ref(parent).model_dump(mode="json"),
            reason=reason,
            additional_input=additional_input,
            additional_output=additional_output,
            max_total_revisions=MAX_WITH_TERMINAL_CUT if terminal_cut else MAX_REVISIONS,
        )
        progress = deepcopy(current_progress)
        identity = str(repair.run_id)
        progress["writing_runs"].append(identity)
        progress["writing_commands"][identity] = command_payload(repair)
        progress.update(writing_run_id=identity, **{key: identity})
        progress[reference_key] = ref.model_dump(mode="json")
        progress.pop("error_code", None)

        def publish(tx):
            current = journal._row(tx, lock=True)
            if current["revision"] != expected_revision:
                raise Conflict("episode_changed_reload_before_action")
            append_runtime(journal.repo, tx, journal.project, ref, grant, "evaluator", replay=True)
            return journal._write(tx, current, progress=progress)

        return archive_write(journal.repo, journal.project, publish)
