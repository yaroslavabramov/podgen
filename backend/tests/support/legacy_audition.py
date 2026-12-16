"""Build archived show-audition/1 entries to exercise replay compatibility."""

from decimal import Decimal
from uuid import uuid5

from podgen.audio.synthesis import speech
from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.episodes.production.providers import model_provider
from podgen.runtime.evaluation.contracts import RunLimits, WritingRunCommand
from podgen.runtime.evaluation.service import WritingEvaluation
from podgen.web.auditions import story
from podgen.web.casting.compilation import compile_production, normalize, semantics
from podgen.writing.behavior import resolve_behavior
from podgen.writing.prompts.snapshot import instruction_snapshot

VERSION = "show-audition/1"


def identity(preset, settings):
    behavior = resolve_behavior("production/1", 1)
    roles = (
        "plan",
        "plan-review",
        "plan-revise",
        "reader-review",
        "fact-review",
        "dual-revise",
        "revision-verification",
        "fact-verification",
        "anchor-repair",
        "plan-target-repair",
    )
    from podgen.writing import plan_editing
    from podgen.writing.plan_editing.contract import instructions as plan_instructions

    release = {role: behavior.instructions(role, preset.config.format).version for role in roles}
    release[plan_editing.KEY] = digest(
        [
            plan_editing.DIRECT,
            *(
                plan_instructions(s, "")
                for s in (
                    "plan-review",
                    "plan-qualifications",
                    "plan-review-revised",
                    "plan-qualifications-revised",
                    plan_editing.POLISH,
                )
            ),
        ]
    )
    from podgen.runtime.evaluation.recording_contract import WIRE, prompt_roles
    from podgen.writing.prompts.composition import read

    roles = ("record-teller", "record-listener")
    if preset.config.format == "dialogue":
        roles = prompt_roles()
        release["recording_wire"] = WIRE["version"]
        release.update(speech.pin(preset.config.hosts))
    release.update({role: digest(read(role + ".md")) for role in roles})
    return digest(
        dict(
            version=VERSION,
            preset=preset.fingerprint,
            settings=settings,
            story=story.VERSION,
            instructions=release,
        )
    )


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
    semantic_settings = dict(settings, cast=semantics(cast))
    fingerprint = identity(preset, semantic_settings)
    existing = store.by_fingerprint(fingerprint)
    if existing:
        return existing
    voices.validate(preset, cast)
    identity_id = uuid5(store.project, str(store.repo.actor_id) + ":" + fingerprint)
    production = compile_production(
        preset,
        settings,
        run_id=identity_id,
        topic=f"Проба ведущих по вымышленной истории «{story.TITLE}». Почему друзья опоздали на поезд?",
        minutes=1.5,
        cutoff=story.CUTOFF,
    )
    raw = production.model_dump(mode="json")
    raw["settings"].pop("duration_reference", None)
    raw["settings"].pop("audio_verification", None)
    # Keep a bounded native render; no recognition or automatic re-recording in an audition.
    raw["settings"]["audio_max_cost_usd"] = str(
        max(Decimal(raw["settings"]["audio_profile"]["reservation_usd"]), Decimal("0.50"))
    )
    production = type(production).model_validate(raw)
    shared = story.admit(store.repo, store.project, production)
    settings_native = production.settings
    command = WritingRunCommand(
        run_id=uuid5(identity_id, "writing"),
        project_id=store.project,
        actor_id=store.repo.actor_id,
        case_id=str(identity_id),
        author_ref=shared,
        writer_profile_ref=settings_native.writer_profile_ref,
        reviewer_profile_ref=settings_native.reviewer_profile_ref,
        planner_profile_ref=settings_native.planner_profile_ref,
        plan_reviewer_profile_ref=settings_native.plan_reviewer_profile_ref,
        plan_mode="own-plan",
        recording=dict(hosts=production.hosts.model_dump(mode="json")) if production.hosts else None,
        max_script_revisions=1,
        limits=RunLimits(
            max_total_input_tokens=196608, max_total_output_tokens=65536, max_elapsed_seconds=600
        ),
    )
    manifest = WritingEvaluation(store.repo, model_provider).prepare(command)
    budget = cost_budget.active(manifest)
    if budget is None:
        raise ContractError("audition_price_unavailable")
    prepared = dict(
        version=VERSION,
        kind="conversation",
        **speech.pin(production.hosts),
        production=production.model_dump(mode="json"),
        command=manifest["command"],
        manifest_hash=digest(manifest),
        max_cost_usd=str(
            Decimal(budget["limit_microusd"]) / 1000000 + Decimal(production.settings.audio_max_cost_usd)
        ),
    )
    return store.insert(identity_id, fingerprint, digest(semantic_settings), settings, prepared)
