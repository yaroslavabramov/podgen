"""Episode preparation pins an immutable show revision without duplicating the coordinator."""

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare
from podgen.persistence.database import one, query

from .commands import validate, validate_budget


def _prepare(store, config, body, *, ensure_research=True):
    repo, project = store.repo, store.project
    with repo.database.read_transaction() as tx:
        store.show(body.show_id, tx)
        show = one(
            tx,
            """SELECT payload FROM web_show_revisions
          WHERE project_id=:p AND show_id=:s AND revision=:v""",
            p=project,
            s=body.show_id,
            v=body.show_revision,
        )
        if show is None:
            raise AccessDenied()
        show = show["payload"]
        previous = one(
            tx,
            """SELECT configuration_hash,actor_id,configuration->'hosts'->>'show_title' AS show_title
               FROM episode_production_runs WHERE project_id=:p AND run_id=:r""",
            p=project,
            r=body.run_id,
        )
        if previous and previous["actor_id"] != repo.actor_id:
            raise Conflict("episode_run_configuration_changed")
        if previous and previous["show_title"] is None:
            # Rebuild the configuration that was pinned before titles were sent to the hosts.
            show = {key: value for key, value in show.items() if key != "name"}
    preset = config.preset(show["preset_id"], show["preset_hash"])
    from .casting.compilation import compile_production, normalize

    if body.storyteller_id is not None:
        cast = normalize(preset, show.get("cast"))
        if len(cast.hosts) != 2 or body.storyteller_id not in {h.id for h in cast.hosts}:
            raise ContractError("episode_storyteller_unavailable")
        value = cast.model_dump(mode="json")
        for host in value["hosts"]:
            host["role"] = "teller" if host["id"] == body.storyteller_id else "listener"
        show = dict(show, cast=value)

    # Replayed starts must match the stored configuration even if the operator changed the offer.
    if not previous and body.max_research_jobs is not None:
        if body.max_research_jobs > preset.research_limit(body.minutes):
            raise ContractError("episode_research_limit_unavailable")

    production = compile_production(
        preset,
        show,
        run_id=body.run_id,
        topic=body.topic,
        minutes=body.minutes,
        cutoff=body.knowledge_cutoff.isoformat(),
        writing_max_cost_usd=body.writing_max_cost_usd,
        max_research_jobs=body.max_research_jobs,
    )
    raw = production.model_dump(mode="json")
    if previous and previous["configuration_hash"] != digest(raw):
        raise Conflict("episode_run_configuration_changed")
    # Replay the complete provider-free preparation: a prior failure may have
    # saved the parent but not yet prepared its deterministic research child.
    if ensure_research:
        prepare(repo, project, production)
    with repo.database.transaction() as tx:
        store.authorize(tx, write=True)
        query(
            tx,
            """INSERT INTO web_episodes(project_id,run_id,actor_id,show_id,show_revision)
          VALUES(:p,:r,:a,:s,:v) ON CONFLICT DO NOTHING""",
            p=project,
            r=body.run_id,
            a=repo.actor_id,
            s=body.show_id,
            v=body.show_revision,
        )
        saved = one(
            tx, "SELECT * FROM web_episodes WHERE project_id=:p AND run_id=:r", p=project, r=body.run_id
        )
        if (saved["actor_id"], saved["show_id"], saved["show_revision"]) != (
            repo.actor_id,
            body.show_id,
            body.show_revision,
        ):
            raise Conflict("episode_membership_changed")


def create(store, config, body):
    _prepare(store, config, body)
    return store.episode_rows(identity=body.run_id)[0]


def start(store, config, body):
    """One durable user action; replay cannot queue another paid production command."""
    from uuid import uuid5

    from podgen.episodes.production.journal import ProductionJournal

    from .commands import validate

    if not config.enable_paid_actions:
        raise ContractError("paid_actions_disabled_on_this_installation")
    identity = uuid5(body.run_id, "web-start-production/1")
    # Serialize admission only. The production worker has a separate execution lock.
    with store.repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as fence:
        store.authorize(fence, write=True)
        key = f"web-start:{store.project}:{body.run_id}"
        query(fence, "SELECT pg_advisory_lock(hashtextextended(:k,0))", k=key)
        try:
            with store.repo.database.read_transaction() as tx:
                store.authorize(tx, write=True)
                previous = one(
                    tx,
                    "SELECT 1 FROM web_commands WHERE project_id=:p AND command_id=:id",
                    p=store.project,
                    id=identity,
                )
            # An admitted command proves preparation finished. Revalidate its exact configuration,
            # but do not reopen the research child while its worker may already be running.
            _prepare(store, config, body, ensure_research=not bool(previous))
            payload = dict(expected_revision=0, reason="Generate episode requested by the user.")
            with store.repo.database.transaction() as tx:
                store.authorize(tx, write=True)
                if not previous:
                    validate(
                        ProductionJournal(store.repo, store.project, body.run_id).read(),
                        "run",
                        payload,
                        paid=True,
                    )
                store.enqueue(identity, body.run_id, "run", payload, tx=tx)
            return store.episode_rows(identity=body.run_id)[0]
        finally:
            query(fence, "SELECT pg_advisory_unlock(hashtextextended(:k,0))", k=key)


def submit_command(store, config, identity, body):
    """Validate a new action and enqueue it within the same authorized write."""
    payload = body.model_dump(mode="json", exclude={"command_id", "operation"}, exclude_none=True)
    with store.repo.database.transaction() as tx:
        store.authorize(tx, write=True)
        previous = one(
            tx,
            "SELECT 1 FROM web_commands WHERE project_id=:p AND command_id=:id",
            p=config.project,
            id=body.command_id,
        )
        # Replays must reach the fingerprint comparison even after the episode advances.
        if not previous:
            episode_journal = ProductionJournal(store.repo, config.project, identity)
            row = episode_journal.read()
            validate(row, body.operation, payload, paid=config.enable_paid_actions)
            validate_budget(episode_journal, row, body.operation, payload)
        job = store.enqueue(body.command_id, identity, body.operation, payload, tx=tx)
    return {k: job[k] for k in ("command_id", "status", "operation", "error_code")}
