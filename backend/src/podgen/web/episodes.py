"""Bind explicit UI intentions to the existing production journal and queue."""

from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare_research_child
from podgen.persistence.database import one

from . import limits, repairs
from .command_admission import Admission, lock_run
from .commands import PRODUCTION_COMMANDS, validate, validate_budget
from .episode_preparation import prepare


def create(store, config, body):
    prepared = prepare(store, config, body)
    if prepared is None:
        return store.episode_rows(identity=body.run_id)[0]
    with store.repo.database.transaction() as tx:
        store.authorize(tx, write=True)
        lock_run(tx, store.project, body.run_id)
        row = prepared.save(tx, store)
    if not store.hosted:
        # Local clients can inspect their commissioned request before queuing.
        prepare_research_child(ProductionJournal(store.repo, store.project, body.run_id), row)
    return store.episode_rows(identity=body.run_id)[0]


def start(store, config, body):
    identity = uuid5(body.run_id, "web-start-production/1")
    payload = dict(expected_revision=0, reason="Generate episode requested by the user.")
    prepared = prepare(store, config, body, start_id=identity)

    def admit(tx):
        if prepared is None:
            raise Conflict("command_admission_changed")
        row = prepared.save(tx, store)
        validate(row, "run", payload, paid=config.enable_paid_actions)
        if store.hosted:
            limits.check_episode(tx, store.project, config.limits, row, payload, None)
        return payload

    request_hash = digest(dict(start=body.model_dump(mode="json")))
    store.enqueue(identity, body.run_id, "run", payload, admission=Admission(request_hash, admit))
    return store.episode_rows(identity=body.run_id)[0]


def _preset(tx, store, config, run_id):
    row = one(
        tx,
        """SELECT r.payload FROM web_episodes e JOIN web_show_revisions r
           ON (e.project_id,e.show_id,e.show_revision)=(r.project_id,r.show_id,r.revision)
           WHERE e.project_id=:p AND e.run_id=:run AND e.actor_id=:actor""",
        p=store.project,
        run=run_id,
        actor=store.repo.actor_id,
    )
    if row is None:
        raise AccessDenied()
    saved = row["payload"]
    return config.preset(saved["preset_id"], saved["preset_hash"])


def submit_command(store, config, identity, body):
    request = body.model_dump(mode="json")
    payload = {k: v for k, v in request.items() if k not in ("command_id", "operation") and v is not None}
    journal = ProductionJournal(store.repo, store.project, identity)

    def admit(tx):
        row = journal.read(tx=tx, lock=True)
        stop = budget_recovery.describe(row, include_retry_cost=store.hosted)
        native = payload
        if store.hosted:
            if body.max_total_usd is not None:
                raise ContractError("episode_budget_unavailable")
            if body.operation == "continue_budget":
                native = limits.resolve(config.limits, stop, payload)
        validate(row, body.operation, native, paid=config.enable_paid_actions, hosted=store.hosted)
        if body.operation in PRODUCTION_COMMANDS:
            validate_budget(stop, body.operation, native)
        if store.hosted and body.operation == "repair":
            native = repairs.resolve(tx, store.project, row, native, limits.require(config.limits))
        elif store.hosted and body.operation in PRODUCTION_COMMANDS:
            preset = None
            if row["phase"] == "research" and not one(
                tx,
                """SELECT 1 FROM web_commands WHERE project_id=:p AND run_id=:r
                   AND operation IN ('run','resume') LIMIT 1""",
                p=store.project,
                r=identity,
            ):
                preset = _preset(tx, store, config, identity)
            limits.check_episode(tx, store.project, config.limits, row, native, preset)
        return native

    request_hash = digest(dict(target=str(identity), command=request))
    job = store.enqueue(
        body.command_id,
        identity,
        body.operation,
        payload,
        admission=Admission(request_hash, admit),
    )
    return {k: job[k] for k in ("command_id", "status", "operation", "error_code")}
