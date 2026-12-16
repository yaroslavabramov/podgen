"""Synthetic operator allowances. No payment service or provider credentials."""

from typing import get_args
from uuid import uuid4

from podgen.domain.canonical import digest
from podgen.episodes.production.contracts import AudioVerification
from podgen.episodes.production.progress import initial_checkpoint
from podgen.web.funding import Funding, FundingPolicy, episode_purchase, ledger
from podgen.web.funding.policy import PaidAction
from tests.episode_production_support import setup_episode

from .support import sign_in, workspace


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


def verified(config, monkeypatch):
    monkeypatch.setenv("FISH_API_KEY", "fixture")
    verification = AudioVerification(
        price=dict(
            usd_per_audio_minute="0.006", source_url="https://example.com/fixture", checked_at="2026-12-01"
        )
    )
    return config.model_copy(
        update=dict(settings=config.settings.model_copy(update=dict(audio_verification=verification)))
    )


def offer_for(database, repo, producer, monkeypatch):
    store = workspace(database, repo.objects, sign_in(database), funding=Funding(policy()))
    config, *_ = setup_episode(store.repo, (store.project, None), producer, monkeypatch, enable_browser=False)
    return store, verified(config, monkeypatch).model_copy(update=dict(target_seconds=840))


def purchase_for(store, config, operation="run", *, preset=None, revision=0, **options):
    payload = dict(expected_revision=revision, **options)
    row = dict(
        run_id=config.run_id,
        configuration=config.model_dump(mode="json"),
        revision=revision,
        progress=initial_checkpoint(config),
    )
    return episode_purchase(
        store,
        uuid4(),
        operation,
        payload,
        row,
        preset=preset,
        request_hash=digest(dict(run=str(config.run_id), operation=operation, payload=payload)),
    )


def reserve(tx, funding, purchase, quote):
    identity = funding.reserve(tx, purchase, quote["quote_hash"])
    return dict(
        project_id=purchase.project_id,
        initiator_id=purchase.initiator_id,
        grant_revision=purchase.grant_revision,
        run_id=purchase.target_id,
        operation=purchase.operation,
        command_id=purchase.job_id,
        admission_id=identity,
    )


def prepare_episode(store, config):
    from podgen.web import episodes
    from podgen.web.config import Preset, WorkspaceSettings
    from podgen.web.contracts import EpisodeInput

    preset = Preset("test", "Science", config)
    settings = WorkspaceSettings({preset.id: preset}, True, True)
    show = store.save_show(
        dict(
            name="History", audience="A general audience", preset_id=preset.id, preset_hash=preset.fingerprint
        )
    )
    episodes.create(
        store,
        settings,
        EpisodeInput(
            run_id=config.run_id,
            show_id=show["id"],
            show_revision=1,
            topic=config.topic,
            minutes=14,
            knowledge_cutoff="2026-12-01",
        ),
    )
    return settings


def submit(store, settings, journal, operation, **fields):
    from podgen.web import episodes
    from podgen.web.contracts import HostedCommandInput

    body = HostedCommandInput(
        command_id=uuid4(), operation=operation, expected_revision=journal.read()["revision"], **fields
    )
    quote = episodes.quote_command(store, settings, journal.run_id, body)
    result = episodes.submit_command(
        store, settings, journal.run_id, body, quote_hash=quote["quote_hash"], available=lambda *a, **kw: True
    )
    assert result["status"] == "queued"
    return body, quote
