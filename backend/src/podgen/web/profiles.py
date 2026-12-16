"""Shared operator presets and language variants for local and hosted projects."""

from dataclasses import dataclass

from pydantic import Field

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.runtime.evaluation.contracts import WritingCostUSD

from .input_types import Input


def require_acceptance_path(config):
    """New hosted masters must support review, acceptance and export."""
    if config.settings.audio_verification is None:
        raise ContractError("hosted_audio_verification_required")


class LongEpisodeLimits(Input):
    """An optional operator offer for new episodes. The client submits the limits it displayed."""

    min_minutes: int = Field(ge=3, le=120, strict=True)
    max_research_jobs: int = Field(ge=1, le=20, strict=True)
    writing_max_cost_usd: WritingCostUSD


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    config: ProductionConfig
    long_episode_limits: LongEpisodeLimits | None = None

    def research_limit(self, minutes):
        offer = self.long_episode_limits
        if offer and minutes >= offer.min_minutes:
            return offer.max_research_jobs
        return self.config.settings.max_research_jobs

    @property
    def fingerprint(self):
        return digest(self.config.model_dump(mode="json"))

    def public(self):
        from .casting.compilation import default_cast

        config = self.config
        return dict(
            id=self.id,
            name=self.name,
            hash=self.fingerprint,
            long_episode_limits=self.long_episode_limits.model_dump() if self.long_episode_limits else None,
            language=config.output_language,
            voice_provider=config.settings.audio_profile.synthesis.provider,
            format=config.format,
            default_cast=default_cast(self).model_dump(mode="json"),
            hosts=[dict(name=h.display_name, character=h.character, role=h.role) for h in config.hosts.hosts]
            if config.hosts
            else [dict(name=config.speaker_label, character="", role="teller")],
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
