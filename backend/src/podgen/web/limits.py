"""Operator ceilings for native generation. No customer pricing or account state."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from podgen.domain import cost_budget
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.persistence.database import one, query
from podgen.sources.acquisition.profile import parse_profile

from . import control
from .input_types import Input
from .profiles import require_acceptance_path

PaidAction = Literal[
    "model_submit",
    "hosted_research_submit",
    "exa_contents",
    "line_research_submit",
    "audio_submit",
    "audio_recognition",
    "audio_replacement",
    "audio_localization",
]
DispatchLimit = Annotated[int, Field(strict=True, ge=1, le=100000)]


def _positive(value):
    if Decimal(value) <= 0:
        raise ValueError("generation_limit_must_be_positive")
    return value


USD = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,5})(\.[0-9]{1,9})?$"), AfterValidator(_positive)]


class GenerationLimits(Input):
    max_minutes: int = Field(strict=True, ge=3, le=120)
    max_research_jobs: int = Field(strict=True, ge=1, le=20)
    max_writing_total_usd: USD
    max_audio_usd: USD
    max_verification_usd: USD
    max_preview_usd: USD
    max_repair_candidates: int = Field(strict=True, ge=1, le=50)
    max_repair_usd: USD
    max_dispatches: dict[PaidAction, DispatchLimit]

    def repair_limit(self, config):
        settings = config.settings
        verify = settings.audio_verification
        if not verify:
            return 0
        unit = Decimal(settings.audio_profile.reservation_usd) + Decimal(verify.reservation_usd)
        return min(
            self.max_repair_candidates,
            self.max_dispatches.get("audio_replacement", 0),
            self.max_dispatches.get("audio_localization", 0),
            int(Decimal(self.max_repair_usd) / unit) if unit else self.max_repair_candidates,
        )

    def require(self, **values):
        for key, value in values.items():
            if Decimal(value) > Decimal(getattr(self, key)):
                raise ContractError("generation_limit_exceeded")


def require(limits):
    if limits is None:
        raise ContractError("generation_limits_required")
    return limits


def _check_profiles(tx, project, refs):
    profiles = query(
        tx,
        """
        SELECT revision_id,artifact_id,kind,payload->>'model_revision_or_alias' AS model,
               payload->>'provider' AS provider,
               CASE WHEN kind='ProcessingProfile' THEN payload END AS acquisition
        FROM artifact_revisions WHERE project_id=:p AND kind IN ('ModelProfile','ProcessingProfile')
        AND revision_id=ANY(CAST(:ids AS uuid[]))""",
        p=project,
        ids=[ref.revision_id for ref in refs],
    ).mappings()
    by_id = {row["revision_id"]: row for row in profiles}
    for ref in refs:
        row = by_id.get(ref.revision_id)
        if not row or row["kind"] != ref.kind or row["artifact_id"] != ref.artifact_id:
            raise ContractError("generation_profile_unavailable")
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


def check_episode(tx, project, limits, row, payload, preset):
    """Apply installation ceilings to the exact configuration locked for this command."""
    limits = require(limits)
    config = ProductionConfig.model_validate(row["configuration"])
    settings = config.settings
    if config.run_id != row["run_id"]:
        raise Conflict("episode_run_configuration_changed")
    if payload.get("retry_recognition"):
        requests = one(
            tx,
            """SELECT count(*) AS n,
                    bool_or(c.status='interrupted' AND c.payload @> '{"retry_recognition": true}'::jsonb) AS recovering
               FROM web_generation_requests g JOIN web_commands c
                 ON c.project_id=g.project_id AND c.command_id=g.job_id
               WHERE g.project_id=:p AND g.target_id=:r AND g.action='audio_recognition' """,
            p=project,
            r=config.run_id,
        )
        if not requests["recovering"] and requests["n"] >= limits.max_dispatches.get("audio_recognition", 0):
            raise ContractError("provider_allowance_exceeded")
    if preset:
        validate_offer(preset, config)
    verify = settings.audio_verification
    if not verify:
        raise ContractError("hosted_audio_verification_required")
    minutes = _minutes(config)
    if Decimal(verify.price.usd_per_audio_minute) * minutes > Decimal(verify.max_cost_usd):
        raise ContractError("insufficient_recognition_budget")
    if Decimal(settings.audio_profile.reservation_usd) > Decimal(settings.audio_max_cost_usd):
        raise ContractError("insufficient_synthesis_budget")
    limits.require(
        max_minutes=minutes,
        max_research_jobs=settings.max_research_jobs,
        max_writing_total_usd=payload.get("max_total_usd")
        or settings.writing_max_cost_usd
        or cost_budget.LIMIT_USD,
        max_audio_usd=settings.audio_max_cost_usd,
        max_verification_usd=verify.max_cost_usd,
    )
    _check_profiles(tx, project, (*_profiles(settings), settings.acquisition.profile_ref))


def check_preview(tx, project, limits, row):
    prepared = row["prepared"]
    config = ProductionConfig.model_validate(prepared["production"])
    if config.run_id != row["audition_id"]:
        raise Conflict("audition_configuration_changed")
    require(limits).require(max_preview_usd=prepared["max_cost_usd"])
    _check_profiles(tx, project, _profiles(config.settings))


def _continuation(limits, stop):
    if limits and stop:
        ceiling = int(Decimal(limits.max_writing_total_usd) * cost_budget.MICRO)
        if ceiling >= stop["retry_cost"]["minimum_total_microusd"]:
            return format(ceiling / cost_budget.MICRO, "f")
    return None


def resolve(limits, stop, payload):
    if not stop or stop["stop_id"] != payload.get("budget_stop_id"):
        raise Conflict("episode_writing_budget_stop_changed")
    amount = _continuation(limits, stop)
    if not amount:
        raise ContractError("episode_continuation_unavailable")
    return dict(payload, max_total_usd=amount)


def can_continue(tx, grant, limits, stop):
    return grant.can_edit and bool(_continuation(limits, stop)) and control.current(tx)["enabled"]
