"""Freeze preview inputs without publication. Only a confirmed job creates native records."""

from decimal import Decimal
from uuid import uuid5

from podgen.audio.synthesis import speech
from podgen.audio.synthesis.providers.common import adapter_version
from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import CodeProducer
from podgen.domain.errors import ContractError
from podgen.runtime.editorial import run_preparation
from podgen.runtime.editorial.contracts import RunLimits, WritingRunCommand
from podgen.runtime.editorial.profiles import load_profiles
from podgen.runtime.editorial.recording_contract import WIRE, prompt_roles
from podgen.runtime.editorial.run_materials import RunMaterials
from podgen.runtime.models.provider_contracts import contract
from podgen.runtime.requests import source_tool_contract
from podgen.runtime.requests.compiler import COMPILER_VERSION
from podgen.writing.behavior import PRODUCTION, resolve_behavior
from podgen.writing.editorial_contract import EditorialInput
from podgen.writing.projections import validate_editorial_content
from podgen.writing.prompts.composition import read
from podgen.writing.prompts.snapshot import instruction_snapshot

from . import preview_scene, story

VERSION = "host-recording-preview/2"
HOSTED_VERSION = "host-recording-preview/3"
SUPPORTED = (VERSION, HOSTED_VERSION)
LIMITS = RunLimits(max_total_input_tokens=196608, max_total_output_tokens=131072, max_elapsed_seconds=180)
MAX_TURNS = 10


def prompts(config):
    if config.hosts:
        return {role: digest(read(role + ".md")) for role in prompt_roles()}
    return {"draft": resolve_behavior(PRODUCTION, 1).instructions("draft", "solo").version}


def scene(config):
    speakers = [h.speaker_id for h in config.hosts.hosts] if config.hosts else [config.speaker_label]
    return preview_scene.plan(speakers)


def writer_payload(original):
    payload = original.model_dump(mode="json")
    payload["timeout_policy"] = dict(rpc_timeout_seconds=120, poll_deadline_seconds=120)
    return payload


def maximum(config, budget):
    if not budget or budget["status"] != "active":
        raise ContractError("audition_price_unavailable")
    return str(
        Decimal(budget["limit_microusd"]) / cost_budget.MICRO
        + Decimal(config.settings.audio_profile.reservation_usd)
    )


def order(generation, project, config):
    """One bounded profile read. Bind model-facing inputs and the native cost policy."""
    source = story.packet(config)
    packet = EditorialInput.model_validate(source)
    validate_editorial_content(packet)
    # The audition ID is derived from these inputs. The final manifest binds that ID separately.
    del source["assignment"]["key"]
    settings = config.settings
    roles = {
        "draft": settings.writer_profile_ref,
        "plan": settings.planner_profile_ref,
        "plan-review": settings.plan_reviewer_profile_ref,
        "reader-review": settings.reviewer_profile_ref,
    }
    profiles = load_profiles(generation, project, roles)
    behavior = resolve_behavior(PRODUCTION, 1)
    for stage, ref in roles.items():
        behavior.validate_model(stage, profiles[ref])
    writer = profiles[settings.writer_profile_ref]
    payload = writer_payload(writer)
    budget = cost_budget.policy(p.model_revision_or_alias for p in profiles.values())
    release = dict(
        compiler=COMPILER_VERSION,
        behavior=behavior.name,
        projection=behavior.projection,
        prompt_cache=behavior.prompt_cache_layout,
        author_plan=behavior.author_plan_handoff,
        source_excerpts=behavior.author_source_excerpts,
        tools=digest(source_tool_contract.create(behavior)) if not config.hosts else None,
        prompts=prompts(config),
        craft=digest(behavior.craft(config.output_language)),
        recording_wire=WIRE if config.hosts else None,
        max_turns=MAX_TURNS if config.hosts else None,
        limits=LIMITS.model_dump(mode="json"),
        provider=contract(writer),
        writer=digest(payload),
        synthesis=adapter_version(settings.audio_profile.synthesis.provider, config.output_language),
        story=story.VERSION,
        source=digest(source),
        scene=preview_scene.VERSION,
        budget=digest(budget),
    )
    return dict(
        version=HOSTED_VERSION,
        kind="conversation",
        **speech.pin(config.hosts),
        release=release,
        scene=scene(config),
        max_cost_usd=maximum(config, budget),
    ), payload


def admit(store, production, payload, version):
    identity = production.run_id
    profile_identity = uuid5(store.project, version + ":profile:" + digest(payload))
    producer = CodeProducer(
        kind="code", component="host-recording-preview", build_id=version, operation_id=profile_identity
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
        recording=dict(hosts=production.hosts.model_dump(mode="json"), max_turns=MAX_TURNS)
        if production.hosts
        else None,
        limits=LIMITS,
    )
    return run_preparation.prepare(RunMaterials(store.repo, store.repo.for_purpose("generation")), command)


@instruction_snapshot()
def materialize(store, journal, generation, production, prepared):
    """Refuse incompatible releases before writing anything or contacting a provider."""
    current, payload = order(generation, store.project, production)
    if digest(dict(current, production=production.model_dump(mode="json"))) != prepared["manifest_hash"]:
        raise ContractError("audition_preview_inputs_changed")
    run_id = uuid5(production.run_id, "writing")
    if journal.run(run_id):
        manifest = journal.manifest(run_id)
    else:
        manifest = admit(store, production, payload, HOSTED_VERSION)
    if digest(cost_budget.active(manifest)) != prepared["release"]["budget"]:
        raise ContractError("audition_preview_price_changed")
    return manifest
