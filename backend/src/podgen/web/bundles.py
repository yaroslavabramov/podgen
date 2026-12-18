"""Portable operator-approved settings. No artifacts from another tenant are referenced at runtime."""

from dataclasses import dataclass
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import Field, JsonValue

from podgen.domain.acquisition import VERSION as ACQUISITION
from podgen.domain.canonical import digest
from podgen.domain.contracts import validate_payload
from podgen.domain.contracts.common import ArtifactRef, CodeProducer
from podgen.domain.errors import ContractError
from podgen.domain.packages import substitute
from podgen.domain.references import walk_values
from podgen.episodes.production import duration_reference
from podgen.persistence.artifact_batch import publish
from podgen.persistence.database import json_text, one, query
from podgen.persistence.publication_plan import ArtifactNode, PublicationBatch
from podgen.persistence.repository import Repository
from podgen.sources.acquisition.profile import parse_profile

from .input_types import Input, Title
from .profiles import LongEpisodeLimits, parse_presets, require_acceptance_path

_ALLOWED = {"ModelProfile", "ProcessingProfile", "Policy"}


class Profile(Input):
    kind: Literal["ModelProfile", "ProcessingProfile", "Policy"]
    payload: dict[str, JsonValue]
    inputs: list[str]

    @property
    def key(self):
        return digest(self.model_dump(mode="json"))


class Template(Input):
    id: str = Field(min_length=1, max_length=100)
    name: Title
    configuration: dict[str, JsonValue]
    long_episode_limits: LongEpisodeLimits | None = None


class Bundle(Input):
    version: Literal["workspace-presets/1"] = "workspace-presets/1"
    profiles: list[Profile] = Field(min_length=1, max_length=512)
    presets: list[Template] = Field(min_length=1, max_length=64)

    @property
    def fingerprint(self):
        return digest(self.model_dump(mode="json"))

    def materialize(self, refs, project, created):
        rows = []
        for item in self.presets:
            config = substitute(item.configuration, refs, {}, {})
            if set(config) - {
                "settings",
                "format",
                "speaker_label",
                "narrator_character",
                "hosts",
                "output_language",
            }:
                raise ContractError("workspace_template_contains_episode_fields")
            if (reference := config["settings"].get("duration_reference")) is not None:
                duration_reference.VoiceCalibration.model_validate(reference)
            config.update(
                run_id=str(uuid5(project, "preset/" + item.id)), topic=item.name, knowledge_cutoff=created
            )
            rows.append(dict(item.model_dump(mode="json", exclude_none=True), configuration=config))
        presets = parse_presets(rows)
        for row, preset in zip(rows, presets.values(), strict=True):
            require_acceptance_path(preset.config)
            row["configuration"] = preset.config.model_dump(mode="json")
        return rows

    def check(self):
        """Verify the entire pack at startup before admitting any account."""
        if next(walk_values(self.model_dump(mode="json")), None) is not None:
            raise ContractError("workspace_raw_reference_forbidden")
        refs = {}
        for i, node in enumerate(self.profiles, start=1):
            if node.key in refs or not set(node.inputs) <= refs.keys():
                raise ContractError("workspace_profile_order")
            payload = substitute(node.payload, refs, {}, {})
            validate_payload(node.kind, payload)
            if node.kind == "ProcessingProfile" and payload["implementation"] == ACQUISITION:
                parse_profile(payload, hosted=True)
            refs[node.key] = ArtifactRef(kind=node.kind, artifact_id=UUID(int=i), revision_id=UUID(int=i))
        self.materialize(refs, NAMESPACE_URL, "2000-01-01")
        return self


def _references(value):
    for _, _, ref in walk_values(value):
        if not isinstance(ref, ArtifactRef) or ref.kind not in _ALLOWED:
            raise ContractError("ineligible_workspace_profile")
        yield ref


def _bind(value, keys):
    if isinstance(value, dict):
        if value.keys() & {"$artifact", "$blob", "$runtime", "$text"}:
            raise ContractError("reserved_workspace_binding")
        if set(value) == {"artifact_id", "revision_id", "kind"}:
            return {"$artifact": keys[ArtifactRef.model_validate(value)]}
        return {k: _bind(v, keys) for k, v in value.items()}
    if isinstance(value, list):
        return [_bind(v, keys) for v in value]
    return value


def _export_profiles(repo, project, initial):
    """Read each eligible dependency once and replace source IDs by content digests."""
    needed = set(initial)
    pending = {}
    while needed:
        for row in repo.get_many(project, sorted(needed, key=lambda r: r.revision_id)):
            if row.episode_id or row.ref.kind not in _ALLOWED:
                raise ContractError("ineligible_workspace_profile")
            deps = set(row.input_refs) | set(_references(row.payload))
            if any(ref.kind not in _ALLOWED for ref in deps):
                raise ContractError("ineligible_workspace_profile")
            pending[row.ref] = (row, deps)
        needed = {ref for _, deps in pending.values() for ref in deps} - pending.keys()
        if len(pending) > 512:
            raise ContractError("workspace_profile_limit")
    keys, profiles = {}, {}
    while pending:
        ready = [ref for ref, (_, deps) in pending.items() if deps <= keys.keys()]
        if not ready:
            raise ContractError("cyclic_workspace_profile")
        level = {}
        for ref in ready:
            row, _ = pending.pop(ref)
            payload = _bind(row.payload, keys)
            if ref.kind == "ProcessingProfile" and payload["implementation"] == ACQUISITION:
                # Account for the hosted execution policy before computing keys for dependents.
                payload["configuration"]["enable_browser"] = False
            node = Profile(
                kind=ref.kind,
                payload=payload,
                inputs=sorted({keys[r] for r in row.input_refs}),
            )
            keys[ref] = node.key
            level[node.key] = node
        profiles.update(sorted(level.items()))
    return list(profiles.values()), keys


def export(repo, project, presets, *, omit_duration_reference=False):
    """An operator reviews this private pack before installation. Nothing is auto-published."""
    templates = []
    for preset in presets.values():
        config = preset.config.model_dump(
            mode="json",
            include={"settings", "format", "speaker_label", "narrator_character", "hosts", "output_language"},
        )
        if config.get("hosts"):
            hosts = config["hosts"]
            hosts.pop("show_title", None)
            hosts.pop("revision_id")
            hosts["revision_id"] = str(uuid5(NAMESPACE_URL, "podgen:hosts:" + digest(hosts)))
        settings = preset.config.settings
        config["settings"].pop("duration_reference", None)
        if settings.duration_reference and not omit_duration_reference and not preset.config.hosts:
            reference = settings.duration_reference
            duration_reference.validate(repo, project, reference, settings.audio_profile.synthesis)
            config["settings"]["duration_reference"] = duration_reference.VoiceCalibration(
                estimate=reference.estimate
            ).model_dump(mode="json")
        templates.append(
            Template(
                id=preset.id,
                name=preset.name,
                configuration=config,
                long_episode_limits=preset.long_episode_limits,
            )
        )
    profiles, keys = _export_profiles(
        repo,
        project,
        (ref for item in templates for ref in _references(item.configuration)),
    )
    return Bundle(
        profiles=profiles,
        presets=[
            item.model_copy(update={"configuration": _bind(item.configuration, keys)}) for item in templates
        ],
    ).check()


@dataclass(frozen=True)
class Installer:
    database: object
    objects: object
    bundle: Bundle
    fingerprint: str

    def __call__(self, tx, project, actor):
        workspace = one(
            tx,
            """SELECT (created_at AT TIME ZONE 'UTC')::date AS created
                        FROM web_workspaces WHERE project_id=:p AND actor_id=:a FOR UPDATE""",
            p=project,
            a=actor,
        )
        if workspace is None or self.bundle.fingerprint != self.fingerprint:
            raise ContractError("workspace_bundle_mismatch")
        if one(
            tx,
            "SELECT 1 FROM web_workspace_presets WHERE project_id=:p AND bundle_hash=:h",
            p=project,
            h=self.fingerprint,
        ):
            return False
        nodes = []
        for profile in self.bundle.profiles:
            key = profile.key
            op = uuid5(project, "workspace-profile/1/" + key)
            producer = CodeProducer(
                kind="code", component="workspace-setup", build_id=self.bundle.version, operation_id=op
            )
            nodes.append(
                ArtifactNode(
                    key, profile.kind, profile.payload, producer, op, input_keys=tuple(profile.inputs)
                )
            )
        repo = Repository(self.database, self.objects, actor)
        revisions = publish(repo, tx, project, PublicationBatch(artifacts=tuple(nodes)))
        refs = {key: rev.ref for key, rev in revisions.items()}
        body = self.bundle.materialize(refs, project, workspace["created"].isoformat())
        query(
            tx,
            """INSERT INTO web_workspace_presets(project_id,bundle_hash,body)
                 VALUES(:p,:hash,CAST(:body AS jsonb))""",
            p=project,
            hash=self.fingerprint,
            body=json_text(body),
        )
        return True
