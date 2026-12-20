from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_serializer, model_validator

from podgen.audio.synthesis.contracts import SparseDirection, SynthesisProfile
from podgen.audio.synthesis.speech import Projection
from podgen.domain.contracts.common import Contract, DecimalString, RuntimeRef, Text


class PriceRate(Contract):
    unit: Literal["characters", "utf8_bytes", "input_tokens", "audio_tokens"]
    usd_per_million: DecimalString
    source_url: Text
    checked_at: Text

    @model_validator(mode="after")
    def positive_rate(self):
        if Decimal(self.usd_per_million) < 0:
            raise ValueError("negative_audio_price")
        return self


class VoiceCandidate(Contract):
    profile_id: Text
    synthesis: SynthesisProfile
    credential_env: Text
    rates: list[PriceRate]
    reservation_usd: DecimalString

    @model_validator(mode="after")
    def unique_units(self):
        if Decimal(self.reservation_usd) <= 0 or len({r.unit for r in self.rates}) != len(self.rates):
            raise ValueError("invalid_audio_cost_reservation")
        return self


class UtteranceSelection(Contract):
    utterance_index: int = Field(ge=0)
    start_char: int = Field(default=0, ge=0)
    end_char: int | None = Field(default=None, gt=0)


class Fragment(Contract):
    fragment_id: Text
    outcome_ref: RuntimeRef
    selections: list[UtteranceSelection] = Field(min_length=1)
    direction: SparseDirection = Field(default_factory=SparseDirection)
    # Dialogue: the voice of each script speaker; a solo fragment keeps its profile voice and saved shape.
    speaker_voices: dict[str, str] = Field(default_factory=dict)
    speech_projection: Projection | None = None

    @model_serializer(mode="wrap")
    def preserve_solo_shape(self, handler):
        data = handler(self)
        if self.speech_projection is None:
            data.pop("speech_projection", None)
        if not data.get("speaker_voices"):
            data.pop("speaker_voices", None)
        return data


class RenderConfig(Contract):
    """Record an accepted script with one voice profile, one synthesis request per fragment."""

    contract: Literal["episode-audio-render/1"] = "episode-audio-render/1"
    run_id: UUID
    profile: VoiceCandidate
    fragments: list[Fragment] = Field(min_length=1, max_length=4096)
    max_cost_usd: DecimalString
    max_verification_usd: DecimalString | None = None
    request_timeout_seconds: float = Field(default=900, ge=1, le=1800)

    @property
    def processing_contract(self):
        from .results import ASSEMBLY_INPUT

        return ASSEMBLY_INPUT

    @model_validator(mode="after")
    def valid_render(self):
        if len({f.fragment_id for f in self.fragments}) != len(self.fragments):
            raise ValueError("duplicate_audio_fragment")
        if Decimal(self.max_cost_usd) <= 0:
            raise ValueError("invalid_audio_budget")
        return self
