"""Exact retained replacement groups for public listening and explicit retries."""

from uuid import UUID, uuid5

from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.audio.local_replacement.contracts import ProposalConfigV2, ProposalConfigV3
from podgen.runtime.evaluation.audio.subject_contracts import AudioSubject
from podgen.runtime.evaluation.audio.subjects import audio_subject


def current_replacements(audio, row, master):
    saved = row["progress"].get("audio_repairs")
    if not saved:
        return None, []
    if master["kind"] != "local_master":
        raise ContractError("episode_repair_master_binding_mismatch")
    with audio.read_operation():
        result = audio_subject(audio, AudioSubject.model_validate(master))["result"]
    edits = {edit["proposal_id"]: edit for edit in result["edits"]}
    pairs = []
    for proposal in saved["proposals"]:
        edit = edits.get(proposal["proposal_id"])
        if edit is None:
            raise ContractError("episode_repair_master_binding_mismatch")
        pairs.append((proposal, edit))
    return result, pairs


def proposal_id(run_id, verification, master, candidate):
    """A finding belongs to one exact reviewed recording, even across orders."""
    if master == verification["master"]:
        return uuid5(run_id, f"episode-repair:{UUID(verification['final_audit_id'])}:{candidate}")
    return uuid5(run_id, f"episode-repair-retry/1:{master['ref']['record_id']}:{candidate}")


def targets(audio, row, config, master, candidate_ids, reason):
    """Select findings on the initial master or exact prior replacement groups after a retry."""
    verify = row["progress"]["audio_verification"]
    settings = config.settings.audio_verification
    localization = dict(
        recognition=settings.recognition, credential_env=settings.credential_env, price=settings.price
    )
    if master == verify["master"]:
        audit = UUID(verify["final_audit_id"])
        return [
            ProposalConfigV3(
                proposal_id=proposal_id(config.run_id, verify, master, candidate),
                comparison_run_id=audio.run_id,
                parent_subject=master,
                recognition_audit_id=audit,
                candidate_id=candidate,
                reason=reason,
                localization=localization,
            )
            for candidate in candidate_ids
        ]
    # Audit timing is stale after a repair. Use frame ranges in the new master.
    result, pairs = current_replacements(audio, row, master)
    by_candidate = {proposal["candidate_id"]: (proposal, edit) for proposal, edit in pairs}
    if not result or any(str(candidate) not in by_candidate for candidate in candidate_ids):
        raise ContractError("episode_repair_requires_current_replacement")
    rate = result["metrics"]["sample_rate_hz"]
    return [
        ProposalConfigV2(
            proposal_id=proposal_id(config.run_id, verify, master, candidate),
            comparison_run_id=audio.run_id,
            parent_subject=master,
            approximate_seconds=(
                by_candidate[str(candidate)][1]["new_start_frame"]
                + by_candidate[str(candidate)][1]["new_end_frame"]
            )
            / (2 * rate),
            sentence_count=1,
            reason=reason,
            localization=localization,
        )
        for candidate in candidate_ids
    ]
