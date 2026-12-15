"""Exact retained replacement groups for public listening and explicit retries."""

from uuid import uuid5

from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.audio.local_replacement.contracts import ProposalConfigV2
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


def retry_configs(audio, row, config, master, candidate_ids, reason):
    """Use the native exact replacement-group timeline, never old audit timings."""
    result, pairs = current_replacements(audio, row, master)
    by_candidate = {proposal["candidate_id"]: (proposal, edit) for proposal, edit in pairs}
    if not result or any(str(candidate) not in by_candidate for candidate in candidate_ids):
        raise ContractError("episode_repair_requires_current_replacement")
    rate = result["metrics"]["sample_rate_hz"]
    settings = config.settings.audio_verification
    return {
        candidate: ProposalConfigV2(
            proposal_id=uuid5(
                config.run_id, f"episode-repair-retry/1:{master['ref']['record_id']}:{candidate}"
            ),
            comparison_run_id=audio.run_id,
            parent_subject=master,
            approximate_seconds=(
                by_candidate[str(candidate)][1]["new_start_frame"]
                + by_candidate[str(candidate)][1]["new_end_frame"]
            )
            / (2 * rate),
            sentence_count=1,
            reason=reason,
            localization=dict(
                recognition=settings.recognition, credential_env=settings.credential_env, price=settings.price
            ),
        )
        for candidate in candidate_ids
    }
