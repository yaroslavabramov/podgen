"""Synthetic operator allowances. No payment service or provider credentials."""

from typing import get_args
from uuid import uuid4

from podgen.web.funding import FundingPolicy, ledger
from podgen.web.funding.policy import PaidAction


def policy(**limits):
    settings = dict(
        max_minutes=120,
        max_research_jobs=10,
        max_writing_total_usd="25",
        max_audio_usd="25",
        max_verification_usd="5",
        max_preview_usd="10",
        max_repair_candidates=12,
        max_repair_usd="20",
        max_commands_per_workspace_day=100,
        max_dispatches={name: 1000 for name in get_args(PaidAction)},
    )
    settings.update(limits)
    return FundingPolicy(
        tariff=dict(
            version="test", episode_credits_per_minute=2, preview_credits=3, repair_credits_per_candidate=5
        ),
        limits=settings,
        variable_costs={name: "1" for name in get_args(PaidAction)},
    )


def credit(database, project_id, amount):
    with database.transaction() as tx:
        return ledger.adjust(
            tx, project_id, uuid4(), "credit", credits=amount, operator="test", reason="Test balance"
        )
