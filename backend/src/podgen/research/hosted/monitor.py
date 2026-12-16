"""Observe a submitted research job without starting the episode coordinator."""

import os

from podgen.domain.errors import Conflict, ContractError

from . import observation
from .commission import checked_request, verify
from .contracts import EXA_AGENT, Approval, ResearchConfig, is_line_request
from .exchange import Exchange
from .state import describe, head


def _recover(journal, job_id):
    """An older or externally advanced job must be proven before entering recovery.

    The general dependency reader handles old manifests with artifact inputs,
    including once-only head adoption. A missing or revoked request must never
    send the enclosing episode back to the submission path.
    """
    saved = head(journal.for_generation())
    if not saved["current"] or saved["current"]["id"] != job_id:
        raise Conflict("hosted_research_provider_job_changed")
    if saved.get("integrity_error"):
        raise ContractError(saved["integrity_error"])


def _request(journal, job_id, attempt):
    previous = attempt.previous
    if previous["current"]["id"] != job_id:
        raise Conflict("hosted_research_provider_job_changed")
    if (
        previous.get("integrity_error")
        or not previous["job_recorded"]
        or previous["current"]["status"] != "in_progress"
    ):
        return None
    value = checked_request(attempt.manifest)
    if is_line_request(value["request"]):
        raise Conflict("hosted_research_provider_job_changed")
    verify(value, Approval.model_validate(attempt.approval["approval"]))
    config = ResearchConfig.model_validate(value["config"])
    if config.run_id != journal.run_id or value["request_blob"]["sha256"] != value["request_hash"]:
        raise ContractError("hosted_research_request_bytes_changed")
    if not os.environ.get(config.profile.credential_env):
        raise ContractError("episode_research_credential_missing")
    return config.profile, value["request"]


def observe(journal, job_id, *, cursor, provider, authorize):
    if cursor is None:
        return _recover(journal, job_id)
    with observation.reservation(journal, cursor, authorize) as attempt:
        if attempt is None:
            return _recover(journal, job_id)
        prepared = _request(journal, job_id, attempt)
        if prepared is None:
            return None
        profile, request = prepared
        exchange = Exchange.plan(journal, attempt.previous, "get")
        price = None
        if request.get("kind") == EXA_AGENT:
            from podgen.research.exa.agent import Agent
            from podgen.research.exa.client import Client

            transport = Client(profile.request_timeout_seconds)
            price = Agent.bind_fee
        else:
            transport = provider(profile)
        captured, _, error = exchange.execute(
            journal, transport, request, os.environ[profile.credential_env], price=price, observation=attempt
        )
        state = describe(journal, captured, approved=True)
        if error:
            state["operation_error"] = error
        return state
