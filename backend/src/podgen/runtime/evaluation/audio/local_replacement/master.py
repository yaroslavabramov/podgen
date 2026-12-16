"""Resolve one exact original master, recognition revision and sentence timeline."""

import hashlib
import json
from dataclasses import dataclass

from podgen.audio.assembly.pcm import view
from podgen.audio.editing.timeline import build
from podgen.audio.recognition.contracts import Recognition
from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError

from ..fidelity.contracts import prefix
from ..fidelity.processing import revisions
from ..subject_contracts import AudioSubject
from ..subjects import audio_subject
from .contracts import ProposalConfigV3


@dataclass(frozen=True)
class Master:
    parent: dict
    audio: bytes
    params: tuple
    frames: int
    timeline: dict
    origin: dict | None
    report: dict | None

    def selection(self, config):
        if isinstance(config, ProposalConfigV3):
            return finding_units(config, self.timeline, self.report)
        if config.approximate_seconds * self.params[2] >= self.frames:
            raise ContractError("local_replacement_time_outside_master")
        return None, time_units(config, self.timeline, self.params)


def checked_parent(journal, payload, *, mismatch):
    """Recheck the approved recording for one operation without retaining it across provider calls."""
    binding = AudioSubject.model_validate(payload["parent_subject"])
    subject = audio_subject(journal, binding)
    blob = BlobRef.model_validate(subject["audio_blob"])
    if blob.sha256 != payload["parent_audio_sha256"]:
        raise ContractError(mismatch)
    audio = journal.base.read_blob(binding.ref, blob)
    if hashlib.sha256(audio).hexdigest() != payload["parent_audio_sha256"]:
        raise ContractError(mismatch)
    return binding, audio


def _recognition(journal, config, parent):
    audit = journal.get(prefix(config.recognition_audit_id) + ":manifest")
    if (
        not audit
        or audit["audio_blob"]["sha256"] != parent["audio_blob"]["sha256"]
        or audit.get("subject_ref") != config.parent_subject.ref.model_dump(mode="json")
    ):
        raise ContractError("local_replacement_recognition_is_for_different_master")
    saved = next(
        (row for row in reversed(revisions(journal, config.recognition_audit_id)) if row["result"]), None
    )
    if not saved:
        raise ContractError("local_replacement_recognition_not_available")
    key = saved["key"] + ":recognition"
    recognized = journal.get(key)
    if recognized["submitted_audio_sha256"] != parent["audio_blob"]["sha256"]:
        raise ContractError("local_replacement_recognition_audio_hash_mismatch")
    origin = dict(
        audit_id=str(config.recognition_audit_id), recognition_ref=journal.ref(key).model_dump(mode="json")
    )
    return recognized["output"], origin, saved["result"].get("report")


def load(journal, config):
    # Resolve local metadata under one read. The object store performs
    # independent authorization for each read across an I/O boundary.
    with journal.read_operation():
        parent = audio_subject(journal, config.parent_subject)
        if config.recognition_audit_id is not None:
            recognized, origin, report = _recognition(journal, config, parent)
        elif parent["kind"] != "local_master":
            raise ContractError("local_replacement_requires_saved_master_recognition")
    ref = config.parent_subject.ref
    audio = journal.base.read_blob(ref, BlobRef.model_validate(parent["audio_blob"]))
    params, frames, pcm = view(audio)
    if config.recognition_audit_id is None:
        timeline = json.loads(
            journal.base.read_blob(ref, BlobRef.model_validate(parent["result"]["timeline_blob"]))
        )
        origin, report = parent["result"].get("recognition_origin"), None
    else:
        timeline = build(
            parent["source"]["source"]["utterances"],
            Recognition.model_validate(recognized),
            pcm,
            params[1],
            params[2],
            frames,
        )
    return Master(parent, audio, params, frames, timeline, origin, report)


def time_units(config, timeline, params):
    point = round(config.approximate_seconds * params[2])
    index = next(
        (i for i, row in enumerate(timeline["units"]) if row["start_frame"] <= point < row["end_frame"]), None
    )
    if index is None:
        raise ContractError("local_replacement_no_sentence_at_time")
    index += config.sentence_offset
    if not 0 <= index < len(timeline["units"]) or index + config.sentence_count > len(timeline["units"]):
        raise ContractError("local_replacement_sentence_selection_outside_master")
    return timeline["units"][index : index + config.sentence_count]


def finding_units(config, timeline, report):
    """Every spoken unit holding the finding's script words; an insertion uses its script position."""
    candidate = next(
        (
            c
            for c in (report or {}).get("candidates", ())
            if c.get("candidate_id") == str(config.candidate_id)
        ),
        None,
    )
    if candidate is None or candidate["kind"] != "script_discrepancy":
        raise ContractError("local_replacement_unknown_finding")
    words = candidate["expected_tokens"]
    if not words:
        index = candidate["expected_token_range"][0]
        tokens = report["expected_tokens"]
        anchor = tokens[min(index, len(tokens) - 1)]
        at = anchor["char_start"] if index < len(tokens) else anchor["char_end"] - 1
        words = [dict(utterance_index=anchor["utterance_index"], char_start=at, char_end=at + 1)]

    def holds(unit, word):
        return any(
            item["utterance_index"] == word["utterance_index"]
            and item["char_start"] < word["char_end"]
            and word["char_start"] < item["char_end"]
            for item in unit["script_ranges"]
        )

    chosen = [i for i, unit in enumerate(timeline["units"]) if any(holds(unit, word) for word in words)]
    if not chosen or not all(any(holds(timeline["units"][i], word) for i in chosen) for word in words):
        raise ContractError("local_replacement_finding_not_in_timeline")
    if chosen != list(range(chosen[0], chosen[-1] + 1)):
        raise ContractError("local_replacement_finding_not_contiguous")
    units = timeline["units"][chosen[0] : chosen[-1] + 1]
    finding = dict(
        audit_id=str(config.recognition_audit_id),
        candidate_id=str(config.candidate_id),
        operation=candidate["operation"],
        expected_text=" ".join(t["text"] for t in candidate["expected_tokens"]),
        recognized_text=" ".join(t["text"] for t in candidate["recognized_tokens"]),
    )
    return finding, units
