"""Installation and workspace settings. A hosted installation has no default acting account."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter

from podgen.domain.canonical import load_unique_json
from podgen.domain.errors import ContractError
from podgen.runtime_config import runtime_value

from .bundles import Bundle
from .identity.oidc import Provider
from .input_types import Input
from .limits import GenerationLimits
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
    limits: GenerationLimits | None = None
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


class WorkerInstallation(Input):
    mode: Literal["hosted"]
    objects: dict
    limits: GenerationLimits | None = None


class Installation(WorkerInstallation):
    provider: Provider
    presets_file: str = Field(min_length=1)
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    registration: Literal["closed", "open"] = "closed"
    traffic: TrafficLimits = Field(default_factory=TrafficLimits)
    approved_subjects: list[str] = Field(default_factory=list)


# Older CLI deployments pass the full installation to both processes.
_WORKER_SETTINGS = TypeAdapter(WorkerInstallation | Installation)


@dataclass(frozen=True)
class WorkspaceSettings(PresetSelection):
    presets: dict[str, Preset]
    enable_paid_actions: bool
    enable_paid_previews: bool
    limits: GenerationLimits | None = None

    def preset(self, identity, fingerprint):
        if not self.presets:
            raise ContractError("workspace_presets_unavailable")
        return super().preset(identity, fingerprint)


@dataclass(frozen=True)
class HostedConfig:
    database_url: str = field(repr=False)
    objects: S3Storage
    provider: Provider | None
    client_secret: str | None = field(repr=False)
    bundle: Bundle | None = field(repr=False)
    bundle_hash: str | None
    enable_paid_actions: bool = False
    enable_paid_previews: bool = False
    limits: GenerationLimits | None = None
    registration: Literal["closed", "open"] = "closed"
    traffic: TrafficLimits = field(default_factory=TrafficLimits)
    approved_subjects: frozenset[str] = field(default_factory=frozenset, repr=False)
    hosted: ClassVar[bool] = True

    @classmethod
    def load(cls, root, raw, paid, previews, *, worker):
        if worker:
            settings = _WORKER_SETTINGS.validate_python(raw)
            browser = dict(provider=None, client_secret=None, bundle=None, bundle_hash=None)
        else:
            settings = Installation.model_validate(raw)
            bundle = Bundle.model_validate(
                load_unique_json((root / settings.presets_file).read_bytes())
            ).check()
            if bundle.fingerprint != settings.bundle_hash:
                raise ContractError("workspace_bundle_mismatch")
            browser = dict(
                provider=settings.provider,
                client_secret=runtime_value("PODGEN_OIDC_CLIENT_SECRET"),
                bundle=bundle,
                bundle_hash=settings.bundle_hash,
                registration=settings.registration,
                traffic=settings.traffic,
                approved_subjects=frozenset(settings.approved_subjects),
            )
        if (paid or previews) and settings.limits is None:
            raise ContractError("generation_limits_required")
        return cls(
            database_url=runtime_value("PODGEN_DATABASE_URL"),
            objects=parse_storage(settings.objects, hosted=True),
            enable_paid_actions=paid,
            enable_paid_previews=previews,
            limits=settings.limits,
            **browser,
        )

    def bind(self, body, *, presets):
        # A rolling installation can temporarily have no current catalogue.
        # Already queued commands retain their saved configuration.
        return WorkspaceSettings(
            parse_presets(body) if presets and body is not None else {},
            self.enable_paid_actions,
            self.enable_paid_previews,
            self.limits,
        )
