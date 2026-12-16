"""Bind offers to native requests without copying scripts, provider messages or credentials."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.persistence.database import one, query
from podgen.research.hosted.contracts import LineResearchProfile
from podgen.runtime.evaluation.episode_editorial_policy import INITIAL_COST_KEY
from podgen.sources.acquisition.profile import parse_profile

from ..profiles import require_acceptance_path
from .policy import Operation


def purchase_key(service, target, replacement=None):
    return digest(dict(service=service, target=str(target), replacement=replacement))


def has_episode(tx, project, run_id):
    """Previous admissions keep their terms even if the preset is no longer sold."""
    return (
        one(
            tx,
            "SELECT 1 FROM web_purchases WHERE project_id=:p AND purchase_key=:key",
            p=project,
            key=purchase_key("episode", run_id),
        )
        is not None
    )


@dataclass(frozen=True)
class Purchase:
    project_id: UUID
    initiator_id: UUID
    grant_revision: int
    job_id: UUID
    operation: Operation
    request_hash: str
    target_id: UUID
    service: str
    units: int
    terms: dict
    profiles: tuple = ()
    replacement: str | None = None

    @property
    def key(self):
        return purchase_key(self.service, self.target_id, self.replacement)

    def check_profiles(self, tx):
        """Validate rates and source policy together before a quote or a credit hold."""
        if not self.profiles:
            return
        profiles = query(
            tx,
            """
            SELECT revision_id,artifact_id,kind,payload->>'model_revision_or_alias' AS model,
                   payload->>'provider' AS provider,
                   CASE WHEN kind='ProcessingProfile' THEN payload END AS acquisition
            FROM artifact_revisions WHERE project_id=:p AND kind IN ('ModelProfile','ProcessingProfile')
            AND revision_id=ANY(CAST(:ids AS uuid[]))""",
            p=self.project_id,
            ids=[ref.revision_id for ref in self.profiles],
        ).mappings()
        by_id = {row["revision_id"]: row for row in profiles}
        for ref in self.profiles:
            row = by_id.get(ref.revision_id)
            if not row or row["kind"] != ref.kind or row["artifact_id"] != ref.artifact_id:
                raise ContractError("purchase_profile_unavailable")
            if ref.kind == "ProcessingProfile":
                parse_profile(row["acquisition"], hosted=True)
            elif row["model"] not in cost_budget.RATES or (
                cost_budget.RATES[row["model"]]["provider"] != row["provider"]
            ):
                raise ContractError("writing_price_unavailable")


def _profiles(settings):
    return (
        settings.writer_profile_ref,
        settings.reviewer_profile_ref,
        settings.planner_profile_ref,
        settings.plan_reviewer_profile_ref,
    )


def _repair(config, payload, progress):
    verify = config.settings.audio_verification
    audit = progress.get("audio_verification")
    candidates = sorted(str(item) for item in payload["candidate_ids"])
    if not verify or not audit or not candidates or len(candidates) != len(set(candidates)):
        raise ContractError("repair_requires_unique_findings")
    master = progress.get("audio_master") or audit["master"]
    if master != audit["master"]:
        active = {row["candidate_id"] for row in progress["audio_repairs"]["proposals"]}
        if not set(candidates) <= active:
            raise Conflict("episode_repair_requires_current_replacement")
    binding = dict(master=digest(master), audit=audit["final_audit_id"], candidates=candidates)
    units = len(candidates)
    terms = dict(repair=binding, **repair_terms(config, units))
    return units, terms, digest(binding)


def repair_terms(config, units):
    """Both the listening view and the quote use the recording's pinned reservations."""
    verify = config.settings.audio_verification
    audio = config.settings.audio_profile.reservation_usd
    return dict(
        asr_rate=verify.price.usd_per_audio_minute,
        costs=dict(
            max_repair_candidates=units,
            max_repair_usd=str((Decimal(audio) + Decimal(verify.reservation_usd)) * units),
        ),
        actions=dict(audio_replacement=units, audio_localization=units),
        reservations=dict(audio_replacement=audio, audio_localization=verify.reservation_usd),
    )


def _minutes(config):
    minutes, remainder = divmod(config.target_seconds, 60)
    if remainder or not 3 <= minutes <= 120:
        raise ContractError("unsupported_episode_duration")
    return minutes


def validate_offer(preset, config, *, initial=None):
    """The assignment and the queued command must fit the same server-side offer."""
    require_acceptance_path(config)
    minutes = _minutes(config)
    offer = preset.long_offer(minutes) or preset.config.settings
    limit = offer.writing_max_cost_usd or cost_budget.LIMIT_USD
    initial = initial or config.settings.writing_max_cost_usd or cost_budget.LIMIT_USD
    if Decimal(initial) > Decimal(limit) or config.settings.max_research_jobs > preset.research_limit(
        minutes
    ):
        raise ContractError("episode_budget_unavailable")


def _production(config, progress, operation, payload, preset):
    settings = config.settings
    minutes = _minutes(config)
    initial = progress.get(INITIAL_COST_KEY) or settings.writing_max_cost_usd or cost_budget.LIMIT_USD
    if preset:
        validate_offer(preset, config, initial=initial)
    writing = payload["max_total_usd"] if operation == "continue_budget" else initial
    costs = dict(
        max_minutes=minutes,
        max_research_jobs=settings.max_research_jobs,
        max_writing_total_usd=writing,
        max_audio_usd=settings.audio_max_cost_usd,
    )
    audio = settings.audio_profile.reservation_usd
    if Decimal(audio) > Decimal(settings.audio_max_cost_usd):
        raise ContractError("insufficient_synthesis_budget")
    actions = dict(
        model_submit=None,
        hosted_research_submit=settings.max_research_jobs,
        exa_contents=None,
        audio_submit=None,
    )
    terms = dict(costs=costs, actions=actions)
    if settings.max_research_jobs > 1:
        actions["line_research_submit"] = None
        terms["line_rate"] = cost_budget.RATES[LineResearchProfile().model]
    reservations = dict(audio_submit=audio)
    if verify := settings.audio_verification:
        # One full delivery alone must fit. The native ledger measures actual
        # frames and also admits any repair deliveries against this ceiling.
        if Decimal(verify.price.usd_per_audio_minute) * minutes > Decimal(verify.max_cost_usd):
            raise ContractError("insufficient_recognition_budget")
        costs["max_verification_usd"] = verify.max_cost_usd
        actions["audio_recognition"] = None
        reservations["audio_recognition"] = verify.max_cost_usd
        if payload.get("retry_recognition"):
            terms["retry_recognition"] = True
    return minutes, dict(terms, reservations=reservations)


def episode_purchase(store, command_id, operation, payload, row, *, request_hash, preset=None):
    config = ProductionConfig.model_validate(row["configuration"])
    if str(config.run_id) != str(row["run_id"]) or payload["expected_revision"] != row["revision"]:
        raise Conflict("episode_changed_reload_before_action")
    progress = row["progress"]
    replacement, profiles = None, ()
    if operation == "repair":
        units, terms, replacement = _repair(config, payload, progress)
        service = "repair"
    elif operation in ("run", "resume", "continue_budget"):
        service = "episode"
        profiles = (*_profiles(config.settings), config.settings.acquisition.profile_ref)
        units, terms = _production(config, progress, operation, payload, preset)
    else:
        raise ContractError("unsupported_paid_operation")
    terms.update(configuration=digest(config.model_dump(mode="json")), revision=row["revision"])
    return Purchase(
        store.project,
        store.initiator_id,
        store.grant_revision,
        command_id,
        operation,
        request_hash,
        config.run_id,
        service,
        units,
        terms,
        profiles,
        replacement,
    )


def preview_purchase(row, *, initiator_id, grant_revision, request_hash):
    prepared = row["prepared"]
    manifest = prepared["manifest_hash"]
    if digest({k: v for k, v in prepared.items() if k != "manifest_hash"}) != manifest:
        raise Conflict("audition_quote_changed")
    config = ProductionConfig.model_validate(prepared["production"])
    if config.run_id != row["audition_id"]:
        raise Conflict("audition_quote_changed")
    terms = dict(
        configuration=manifest,
        revision=row["confirmation_version"],
        costs=dict(max_preview_usd=prepared["max_cost_usd"]),
        actions=dict(model_submit=None, audio_submit=1),
        reservations=dict(audio_submit=config.settings.audio_profile.reservation_usd),
    )
    return Purchase(
        row["project_id"],
        initiator_id,
        grant_revision,
        row["audition_id"],
        "preview",
        request_hash,
        row["audition_id"],
        "preview",
        1,
        terms,
        _profiles(config.settings),
    )
