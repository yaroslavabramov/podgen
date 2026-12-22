"""Shared operator presets and language variants for local and hosted projects."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.audio.synthesis.registry import adapter
from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.runtime.editorial.contracts import WritingCostUSD

from .input_types import Input


def require_acceptance_path(config):
    """New hosted masters must support review, acceptance and export."""
    if config.settings.audio_verification is None:
        raise ContractError("hosted_audio_verification_required")
    # Compile a minimal request locally. This exercises the same format, cast
    # and option checks as delivery before the first research request.
    profile = config.settings.audio_profile.synthesis
    voices = {h.speaker_id: h.voice_id for h in config.hosts.hosts} if config.hosts else {}
    source = SynthesisInput(
        output_language=config.output_language,
        speaker_voices=voices,
        utterances=[
            dict(utterance_id=UUID(int=i), speaker=speaker, text=".")
            for i, speaker in enumerate(voices or [config.speaker_label])
        ],
    )
    adapter(profile.provider).prepare(profile, source)


class LongEpisodeLimits(Input):
    """Optional higher limits selected by requested duration."""

    min_minutes: int = Field(ge=3, le=120, strict=True)
    max_research_jobs: int = Field(ge=1, le=20, strict=True)
    writing_max_cost_usd: WritingCostUSD


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    config: ProductionConfig
    long_episode_limits: LongEpisodeLimits | None = None

    def long_offer(self, minutes):
        offer = self.long_episode_limits
        return offer if offer and minutes >= offer.min_minutes else None

    def research_limit(self, minutes, *, policy=None):
        limit = (self.long_offer(minutes) or self.config.settings).max_research_jobs
        return min(limit, policy.max_research_jobs) if policy else limit

    def max_minutes(self, policy):
        verify = self.config.settings.audio_verification
        maximum = policy.max_minutes if policy else 120
        if verify and (rate := Decimal(verify.price.usd_per_audio_minute)) > 0:
            maximum = min(maximum, int(Decimal(verify.max_cost_usd) / rate))
        return maximum

    @property
    def fingerprint(self):
        return digest(self.config.model_dump(mode="json"))

    def _description(self):
        from .casting.compilation import default_cast

        config = self.config
        return dict(
            id=self.id,
            name=self.name,
            hash=self.fingerprint,
            language=config.output_language,
            voice_provider=config.settings.audio_profile.synthesis.provider,
            format=config.format,
            default_cast=default_cast(self).model_dump(mode="json"),
            hosts=[
                dict(name=h.display_name, character=h.character, role=h.role, voice_id=h.voice_id)
                for h in config.hosts.hosts
            ]
            if config.hosts
            else [
                dict(
                    name=config.speaker_label,
                    character=config.narrator_character or "",
                    role="teller",
                    voice_id=config.settings.audio_profile.synthesis.voice_id,
                )
            ],
        )

    def public(self):
        offer = self.long_episode_limits
        return dict(self._description(), long_episode_limits=offer.model_dump() if offer else None)

    def hosted(self, policy):
        maximum = self.max_minutes(policy)
        long = self.long_offer(maximum)
        return dict(
            self._description(),
            min_minutes=3,
            max_minutes=maximum,
            max_research_jobs=self.research_limit(3, policy=policy),
            long_episode_limits=dict(
                min_minutes=long.min_minutes,
                max_research_jobs=self.research_limit(long.min_minutes, policy=policy),
            )
            if long
            else None,
        )


def parse_presets(items, languages=()):
    from .languages import variants

    presets = {}
    for item in items:
        preset = Preset(
            item["id"],
            item["name"],
            ProductionConfig.model_validate(item["configuration"]),
            LongEpisodeLimits.model_validate(item["long_episode_limits"])
            if item.get("long_episode_limits") is not None
            else None,
        )
        if preset.id in presets:
            raise ContractError("web_duplicate_preset")
        presets[preset.id] = preset
    return variants(presets, list(languages))


class PresetSelection:
    presets: dict[str, Preset]

    def preset(self, identity, fingerprint):
        preset = self.presets.get(identity)
        if preset is None or preset.fingerprint != fingerprint:
            raise ContractError("production_preset_changed_or_unavailable")
        return preset
