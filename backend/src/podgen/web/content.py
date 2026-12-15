"""Model-independent public views of exact retained editorial and media artifacts."""

from uuid import uuid5

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.episodes.production import review
from podgen.episodes.production.repair_targets import current_replacements
from podgen.runtime.evaluation.audio.fidelity.processing import revisions
from podgen.runtime.evaluation.audio.subject_contracts import AudioSubject
from podgen.runtime.evaluation.audio.subjects import audio_subject

from .editorial import editorial  # noqa: F401
from .sources import sources  # noqa: F401


def master(repo, project, row):
    if row["progress"].get("audio_verification"):
        _, audio, _, binding = review.context(repo, project, row)
    else:
        from podgen.runtime.evaluation.audio.journal import AudioJournal

        if row["status"] not in ("assembled", "accepted") or not row["progress"].get("assembly_ref"):
            raise ContractError("episode_master_unavailable")
        audio = AudioJournal(repo, project, uuid5(row["run_id"], "audio-render/1"))
        binding = dict(kind="assembly", ref=row["progress"]["assembly_ref"])
    subject = AudioSubject.model_validate(binding)
    resolved = audio_subject(audio, subject)
    return audio, subject, resolved


def findings(repo, project, row):
    config, audio, verification, current = review.context(repo, project, row)
    audit = review.final_audit(audio, config, verification)
    from podgen.runtime.evaluation.audio.fidelity.contracts import prefix

    manifest = audio.get(prefix(audit.audit_id) + ":manifest")
    rate = manifest["transport_proof"]["sample_rate_hz"]
    records = revisions(audio, audit.audit_id)
    active = records[-1] if records else None
    report = active["result"]["report"] if active and active["result"] else None
    if report is None:
        raise ContractError("audio_findings_unavailable")
    replacement, pairs = current_replacements(audio, row, current)
    rate_now = replacement["metrics"]["sample_rate_hz"] if replacement else None
    # Findings remain inspectable after repair, but cannot be applied to the replacement master.
    return dict(
        candidates=[
            {
                "id": c["candidate_id"],
                "route": c["review_route"],
                "expected": " ".join(t["text"] for t in c["expected_tokens"]),
                "recognized": " ".join(t["text"] for t in c["recognized_tokens"]),
                "script_spans": candidate_script_spans(c, report["expected_tokens"]),
                "start_seconds": c["audio_range"]["start_frame"] / rate,
                "end_seconds": c["audio_range"]["end_frame"] / rate,
            }
            for c in report["candidates"]
            if c["kind"] == "script_discrepancy"
        ],
        can_repair=row["status"] == "assembled" and current == verification["master"],
        matches_current_master=current == verification["master"],
        repair_master_id=current["ref"]["record_id"] if replacement else None,
        repair_master_sha256=replacement["master_pcm_blob"]["sha256"] if replacement else None,
        can_repair_new_takes=row["status"] == "assembled" and bool(pairs),
        repairs=[
            dict(
                proposal,
                start_seconds=edit["new_start_frame"] / rate_now,
                end_seconds=edit["new_end_frame"] / rate_now,
                context_seconds=edit["context_seconds"],
                script_spans=script_spans(edit["script_ranges"]),
            )
            for proposal, edit in pairs
        ],
    )


def media_path(repo, project, row):
    audio, binding, subject = master(repo, project, row)
    blob = BlobRef.model_validate(subject["audio_blob"])
    # Resolve the subject through the authorized archive, not a browser-supplied storage key.
    # FileObjectStore is the explicit storage capability of this local installation.
    audio.base.authorize_many([binding.ref])
    path = repo.objects._path(project, blob.storage_key)
    if path.stat().st_size != blob.byte_length:
        raise ContractError("blob_integrity_error")
    return path, blob


def script_spans(selectors):
    """Compact exact character selections by utterance, preserving source order."""
    spans = {}
    for selector in selectors:
        identity = selector["utterance_id"]
        span = spans.setdefault(
            identity,
            dict(utterance_id=identity, char_start=selector["char_start"], char_end=selector["char_end"]),
        )
        span["char_start"] = min(span["char_start"], selector["char_start"])
        span["char_end"] = max(span["char_end"], selector["char_end"])
    return list(spans.values())


def candidate_script_spans(candidate, expected_tokens):
    """Insertions have no selected script words; retain their exact text boundary."""
    spans = script_spans(candidate["script_selectors"])
    if spans or candidate.get("operation") != "insert" or not expected_tokens:
        return spans
    index = candidate["expected_token_range"][0]
    token = expected_tokens[min(index, len(expected_tokens) - 1)]
    offset = token["char_start"] if index < len(expected_tokens) else token["char_end"]
    return [dict(utterance_id=token["utterance_id"], char_start=offset, char_end=offset)]
