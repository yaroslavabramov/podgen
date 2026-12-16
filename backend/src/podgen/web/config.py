"""Installation and workspace settings. A hosted installation has no default acting account."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import Field

from podgen.domain.canonical import load_unique_json
from podgen.domain.errors import ContractError

from .bundles import Bundle
from .funding import FundingPolicy
from .identity.oidc import Provider
from .input_types import Input
from .profiles import LongEpisodeLimits as LongEpisodeLimits
from .profiles import Preset, PresetSelection, parse_presets
from .service.traffic import TrafficLimits
from .storage import S3Storage, parse_storage


@dataclass
class WebConfig(PresetSelection):
    database_url: str = field(repr=False)
    project: UUID
    actor: UUID
    objects: Path | S3Storage
    presets: dict[str, Preset] = field(default_factory=dict)
    enable_paid_actions: bool = False
    enable_paid_previews: bool = False
    frontend: Path = field(default_factory=lambda: Path(__file__).resolve().parents[4] / "frontend/dist")
    funding: FundingPolicy | None = None
    hosted: ClassVar[bool] = False

    @classmethod
    def load(cls, path, *, enable_paid_actions=False, enable_paid_previews=False, worker=False):
        path = Path(path)
        raw = load_unique_json(path.read_bytes())
        if raw.get("mode") == "hosted":
            return HostedConfig.load(
                path.parent, raw, enable_paid_actions, enable_paid_previews, worker=worker
            )
        if raw.get("mode", "local") != "local":
            raise ContractError("unknown_web_installation")
        return cls(
            raw["database_url"],
            UUID(raw["project"]),
            UUID(raw["actor"]),
            parse_storage(raw["objects"], hosted=False),
            parse_presets(raw.get("presets", []), raw.get("show_languages", [])),
            enable_paid_actions,
            enable_paid_previews,
        )


def runtime_value(name):
    path = os.environ.get(name + "_FILE")
    direct = os.environ.get(name)
    if path and direct:
        raise ContractError("conflicting_runtime_secret", name)
    secret = Path(path).read_text().rstrip("\r\n") if path else direct
    if not secret:
        raise ContractError("missing_runtime_secret", name)
    return secret


class Installation(Input):
    mode: Literal["hosted"]
    objects: dict
    provider: Provider
    presets_file: str = Field(min_length=1)
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    registration: Literal["closed", "open"] = "closed"
    traffic: TrafficLimits = Field(default_factory=TrafficLimits)
    approved_subjects: list[str] = Field(default_factory=list)
    funding: FundingPolicy | None = None


@dataclass(frozen=True)
class WorkspaceSettings(PresetSelection):
    presets: dict[str, Preset]
    enable_paid_actions: bool
    enable_paid_previews: bool

    def preset(self, identity, fingerprint):
        if not self.presets:
            raise ContractError("workspace_presets_unavailable")
        return super().preset(identity, fingerprint)


@dataclass(frozen=True)
class HostedConfig:
    database_url: str = field(repr=False)
    objects: S3Storage
    provider: Provider
    client_secret: str | None = field(repr=False)
    bundle: Bundle | None = field(repr=False)
    bundle_hash: str
    enable_paid_actions: bool = False
    enable_paid_previews: bool = False
    funding: FundingPolicy | None = None
    registration: Literal["closed", "open"] = "closed"
    traffic: TrafficLimits = field(default_factory=TrafficLimits)
    approved_subjects: frozenset[str] = field(default_factory=frozenset, repr=False)
    hosted: ClassVar[bool] = True

    @classmethod
    def load(cls, root, raw, paid, previews, *, worker):
        settings = Installation.model_validate(raw)
        bundle = None
        if not worker:
            bundle = Bundle.model_validate(
                load_unique_json((root / settings.presets_file).read_bytes())
            ).check()
            if bundle.fingerprint != settings.bundle_hash:
                raise ContractError("workspace_bundle_mismatch")
        if (paid or previews) and settings.funding is None:
            raise ContractError("funding_policy_required")
        return cls(
            database_url=runtime_value("PODGEN_DATABASE_URL"),
            objects=parse_storage(settings.objects, hosted=True),
            provider=settings.provider,
            client_secret=None if worker else runtime_value("PODGEN_OIDC_CLIENT_SECRET"),
            bundle=bundle,
            bundle_hash=settings.bundle_hash,
            enable_paid_actions=paid,
            enable_paid_previews=previews,
            funding=settings.funding,
            registration=settings.registration,
            traffic=settings.traffic,
            approved_subjects=frozenset(settings.approved_subjects),
        )

    def bind(self, body, *, presets):
        # A rolling installation can temporarily have no current catalogue.
        # Existing admissions and their receipts remain bound to their own terms.
        return WorkspaceSettings(
            parse_presets(body) if presets and body is not None else {},
            self.enable_paid_actions,
            self.enable_paid_previews,
        )
