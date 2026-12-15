"""Episode brief and document identifiers shared by research and writing."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from podgen.audio.duration_reference import VoiceDurationEstimate
from podgen.domain.role_output import FullText, RoleOutput


class EditorialDuration(RoleOutput):
    target_seconds: int = Field(gt=0)
    min_seconds: int = Field(gt=0)
    max_seconds: int = Field(gt=0)

    @model_validator(mode="after")
    def order(self):
        if not self.min_seconds <= self.target_seconds <= self.max_seconds:
            raise ValueError("editorial_invalid_duration_range")
        return self


class EditorialSpeaker(RoleOutput):
    label: FullText
    function: FullText
    speech_register: FullText


class Assignment(RoleOutput):
    key: FullText
    title: FullText
    question: FullText
    audience: FullText
    listener_outcome: FullText
    format: Literal["solo", "dialogue"]
    output_language: FullText
    speakers: list[EditorialSpeaker] = Field(min_length=1)
    duration: EditorialDuration
    knowledge_cutoff: FullText
    required_topics: list[FullText]
    excluded_topics: list[FullText] = Field(default_factory=list)
    style_guidance: list[FullText] = Field(default_factory=list)
    listener_profile: FullText | None = None
    genre: FullText | None = None
    duration_estimate: VoiceDurationEstimate | None = None

    @model_validator(mode="after")
    def duration_voice_scope(self):
        if self.duration_estimate is not None and (
            self.format != "solo"
            or self.output_language.lower().replace("_", "-").split("-")[0] not in ("ru", "en")
            or self.duration_estimate.synthesis.output_language != self.output_language
        ):
            raise ValueError("duration_estimate_assignment_mismatch")
        return self

    @model_serializer(mode="wrap")
    def preserve_historical_shape(self, handler):
        data = handler(self)
        for field in ("listener_profile", "genre", "duration_estimate"):
            if data.get(field) is None:
                data.pop(field, None)
        return data


class SourceDocument(RoleOutput):
    key: FullText
    title: FullText
    source_path: FullText
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    purpose: Literal["brief", "dossier", "primary"]
