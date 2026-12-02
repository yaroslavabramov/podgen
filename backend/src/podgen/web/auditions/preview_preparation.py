"""Versioned short recording admission; production prompts and native journal stay authoritative."""

from decimal import Decimal
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import CodeProducer
from podgen.domain.errors import ContractError
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation import cost_budget
from podgen.runtime.evaluation.contracts import RunLimits, WritingRunCommand
from podgen.runtime.evaluation.profiles import load_profile
from podgen.runtime.evaluation.recording_stage import WIRE
from podgen.runtime.evaluation.service import WritingEvaluation
from podgen.writing.prompts.composition import read
from podgen.writing.prompts.snapshot import instruction_snapshot

from ..casting.compilation import compile_production, normalize, semantics
from . import preview_scene, story

VERSION = "host-recording-preview/2"


@instruction_snapshot()
def prepare(store, config, body, voices):
    preset = config.preset(body.preset_id, body.preset_hash)
    cast = normalize(preset, body.cast)
    settings = dict(
        preset_id=preset.id,
        preset_hash=preset.fingerprint,
        cast=cast.model_dump(mode="json"),
        audience=body.audience,
    )
    semantic = dict(settings, cast=semantics(cast))
    roles = ["record-teller", "record-listener"] if preset.config.hosts else ["draft"]
    if preset.config.hosts and WIRE["version"] == "recorded-turns/5":
        roles.append("record-opening")
    release = {role: digest(read(role + ".md")) for role in roles if role != "draft"}
    # The preset pins the solo writer configuration; its production draft prompt is pinned by native admission.
    if not preset.config.hosts:
        from podgen.writing.behavior import resolve_behavior

        release["draft"] = resolve_behavior("production/1", 1).instructions("draft", "solo").version
    fingerprint = digest(
        dict(
            version=VERSION,
            settings=semantic,
            scene=preview_scene.VERSION,
            story=story.VERSION,
            prompts=release,
            recording_wire=WIRE,
        )
    )
    existing = store.by_fingerprint(fingerprint)
    if existing:
        return existing
    voices.validate(preset, cast)
    identity = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
    production = compile_production(
        preset,
        settings,
        run_id=identity,
        topic="A fictional coffee stop and a missed train",
        minutes=preview_scene.SECONDS / 60,
        cutoff="2026-12-02",
    )
    raw = production.model_dump(mode="json")
    raw["settings"].pop("duration_reference", None)
    raw["settings"].pop("audio_verification", None)
    production = type(production).model_validate(raw)
    generation = Repository(
        store.repo.database, store.repo.objects, store.repo.actor_id, purpose="generation"
    )
    original = load_profile(generation, store.project, production.settings.writer_profile_ref, "draft")
    payload = original.model_dump(mode="json")
    payload["timeout_policy"] = dict(rpc_timeout_seconds=120, poll_deadline_seconds=120)
    profile_identity = uuid5(store.project, VERSION + ":profile:" + digest(payload))
    producer = CodeProducer(
        kind="code", component="host-recording-preview", build_id=VERSION, operation_id=profile_identity
    )
    profile = store.repo.create(
        store.project,
        "ModelProfile",
        payload,
        producer=producer,
        operation_id=profile_identity,
    )
    shared = story.admit(store.repo, store.project, production)
    command = WritingRunCommand(
        run_id=uuid5(identity, "writing"),
        project_id=store.project,
        actor_id=store.repo.actor_id,
        case_id=str(identity),
        author_ref=shared,
        writer_profile_ref=profile.ref,
        reviewer_profile_ref=production.settings.reviewer_profile_ref,
        planner_profile_ref=production.settings.planner_profile_ref,
        plan_reviewer_profile_ref=production.settings.plan_reviewer_profile_ref,
        plan_mode="own-plan",
        max_script_revisions=0,
        recording=dict(hosts=production.hosts.model_dump(mode="json"), max_turns=10)
        if production.hosts
        else None,
        limits=RunLimits(
            max_total_input_tokens=196608, max_total_output_tokens=131072, max_elapsed_seconds=180
        ),
    )
    manifest = WritingEvaluation(store.repo, None).prepare(command)
    budget = cost_budget.active(manifest)
    if budget is None:
        raise ContractError("audition_price_unavailable")
    speakers = (
        [h.speaker_id for h in production.hosts.hosts] if production.hosts else [production.speaker_label]
    )
    scene = preview_scene.plan(speakers)
    prepared = dict(
        version=VERSION,
        kind="conversation",
        production=production.model_dump(mode="json"),
        command=manifest["command"],
        scene=scene,
        max_cost_usd=str(
            Decimal(budget["limit_microusd"]) / 1000000
            + Decimal(production.settings.audio_profile.reservation_usd)
        ),
    )
    prepared["manifest_hash"] = digest(prepared)
    return store.insert(identity, fingerprint, digest(semantic), settings, prepared)
