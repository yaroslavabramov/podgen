"""Explicit local installation configuration; no discovery of other users' experiment files."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from pydantic import Field

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.runtime.evaluation.contracts import WritingCostUSD

from .input_types import Input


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


@dataclass
class WebConfig:
    database_url: str
    project: UUID
    actor: UUID
    objects: Path
    presets: dict[str, Preset] = field(default_factory=dict)
    enable_paid_actions: bool = False
    enable_paid_previews: bool = False
    frontend: Path = field(default_factory=lambda: Path(__file__).resolve().parents[4] / "frontend/dist")

    @classmethod
    def load(cls, path, *, enable_paid_actions=False, enable_paid_previews=False):
        raw = json.loads(Path(path).read_text())
        presets = {}
        for item in raw.get("presets", []):
            preset = Preset(
                item["id"],
                item["name"],
                ProductionConfig.model_validate(item["configuration"]),
                LongEpisodeLimits.model_validate(item["long_episode_limits"])
                if "long_episode_limits" in item
                else None,
            )
            if preset.id in presets:
                raise ContractError("web_duplicate_preset")
            presets[preset.id] = preset
        from .languages import variants

        presets = variants(presets, raw.get("show_languages", []))
        return cls(
            raw["database_url"],
            UUID(raw["project"]),
            UUID(raw["actor"]),
            Path(raw["objects"]).resolve(),
            presets,
            enable_paid_actions,
            enable_paid_previews,
        )

    def preset(self, identity, fingerprint):
        preset = self.presets.get(identity)
        if preset is None or preset.fingerprint != fingerprint:
            raise ContractError("production_preset_changed_or_unavailable")
        return preset
