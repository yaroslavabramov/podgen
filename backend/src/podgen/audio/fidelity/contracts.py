from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from podgen.domain.contracts.common import BlobRef, Contract


class ReviewRange(Contract):
    start_frame: int = Field(ge=0)
    end_frame: int = Field(gt=0)
    basis: Literal["matched_segment_timestamps", "neighbor_anchors_or_full_audio_edges"]
    margin_frames: int = Field(ge=0)
    boundary_precision: Literal["recognizer_hypothesis"]


class Candidate(Contract):
    candidate_id: UUID
    kind: Literal["script_discrepancy", "recognition_uncertainty"]
    recognized_token_range: list[int] = Field(min_length=2, max_length=2)
    script_selectors: list[dict[str, JsonValue]]
    audio_range: ReviewRange
    status: Literal["pending_audio_adjudication", "inconclusive"]
    clip_status: Literal["ready_for_extraction", "extracted", "range_exceeds_review_limit"]
    conclusion: Literal["candidate_only_not_confirmed_tts_error"]
    operation: Literal["replace", "insert", "delete"] | None = None
    expected_token_range: list[int] | None = None
    expected_tokens: list[dict[str, JsonValue]] | None = None
    recognized_tokens: list[dict[str, JsonValue]] | None = None
    expected_context: list[dict[str, JsonValue]] | None = None
    issue: dict[str, JsonValue] | None = None
    timing_uncertainties: list[dict[str, JsonValue]] = Field(default_factory=list)
    clip_blob: BlobRef | None = None
    extraction: dict[str, JsonValue] | None = None


class AlignmentProvenance(Contract):
    contract: Literal["kaldialign-text-alignment/1"]
    engine: Literal["kaldialign"]
    engine_version: Literal["0.12.0"]
    merge_compounds: Literal["alphabetic_literal_units_only"]
    sclite_mode: Literal[False]
    integer_rule: Literal["num2words-ru-integer-forms/1", "num2words-en-integer-forms/1"]
    compound_rule: Literal["literal-alphabetic-compound-equivalence/1"]


class CandidateV7(Candidate):
    review_route: Literal["automatic_repair", "recognition_variant", "user_confirmation"]


class CandidateReportV7(Contract):
    contract: Literal["literal-fidelity-candidates/7"]
    normalization_contract: Literal["literal-ru-case-punctuation-yo/3"]
    normalization_equivalences: list[dict[str, JsonValue]] = Field(default_factory=list)
    expected_tokens: list[dict[str, JsonValue]]
    recognized_tokens: list[dict[str, JsonValue]]
    candidates: list[CandidateV7]
    recognition_uncertainties: list[dict[str, JsonValue]]
    localization_status: Literal["uncertain", "mapped"] = "uncertain"
    edit_distance_diagnostic: int = Field(ge=0)
    expected_token_count: int = Field(ge=0)
    audio_review_status: Literal["pending"]
    production_ready: Literal[False]
    decision: Literal["candidates_generated"]
    review_routing: Literal["fidelity-review-routing/3", "fidelity-review-routing-en/1"]
    alignment: AlignmentProvenance
