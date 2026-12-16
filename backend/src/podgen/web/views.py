"""Browser response contracts. Fields absent from these types stay in the technical archive."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, JsonValue

from .casting.contracts import CastInput
from .contracts import ShowInput
from .identity.memberships import Member
from .issues import Issue
from .profiles import LongEpisodeLimits


class Workspace(BaseModel):
    project_id: UUID
    role: Literal["owner", "editor", "viewer"]
    can_spend: bool
    revision: int


class Session(BaseModel):
    account_id: UUID
    workspaces: list[Workspace]
    csrf_token: str


class Members(BaseModel):
    items: list[Member]
    next_cursor: UUID | None


class Host(BaseModel):
    name: str
    role: str
    character: str


class PresetDescription(BaseModel):
    id: str
    name: str
    hash: str
    language: str
    voice_provider: str
    format: Literal["solo", "dialogue"]
    default_cast: CastInput
    hosts: list[Host]


class Preset(PresetDescription):
    long_episode_limits: LongEpisodeLimits | None


class ResearchLimits(BaseModel):
    min_minutes: int
    max_research_jobs: int


class HostedPreset(PresetDescription, ResearchLimits):
    max_minutes: int
    long_episode_limits: ResearchLimits | None


class Options(BaseModel):
    paid_actions: bool
    paid_previews: bool


class WorkspaceSession(Workspace, Options):
    presets: list[HostedPreset]
    account_id: UUID
    spending_paused: bool
    presets_available: bool
    checkout: Literal[False] = False


class Deferred(BaseModel):
    name: str
    reason: str


class LocalSession(Options):
    presets: list[Preset]
    csrf_token: str
    actor_id: UUID
    project_id: UUID
    deferred: list[Deferred]


class Show(ShowInput):
    id: UUID
    revision: int


class Suggestion(BaseModel):
    id: str
    name: str
    description: str


class Suggestions(BaseModel):
    version: str
    manners: list[Suggestion]
    relationships: list[Suggestion]


class Voice(BaseModel):
    id: str
    name: str
    description: str | None
    language: str | None
    gender: str | None
    has_sample: bool
    sample_url: str | None


class Voices(BaseModel):
    provider: str
    items: list[Voice]
    next_cursor: str | None


class PreviewSettings(BaseModel):
    preset_id: str
    preset_hash: str
    audience: str
    cast: CastInput


class Line(BaseModel):
    speaker: str
    text: str


class Preview(BaseModel):
    id: UUID
    status: str
    phase: str | None
    settings_hash: str
    settings: PreviewSettings
    created_at: datetime
    updated_at: datetime
    confirmation: str
    error_code: Issue | None
    utterances: list[Line] | None
    has_audio: bool


class LocalPreview(Preview):
    error_code: str | None
    settings: dict[str, JsonValue]
    max_cost_usd: str
    cost: dict[str, JsonValue] | None


class Previews(BaseModel):
    items: list[Preview]
    next_cursor: UUID | None


class LocalPreviews(Previews):
    items: list[LocalPreview]
