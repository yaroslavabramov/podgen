"""Bind explicit UI intentions to the existing production journal and queue."""

from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production import budget_recovery
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import prepare_research_child
from podgen.persistence.database import one

from .command_admission import Admission, lock_run
from .commands import PRODUCTION_COMMANDS, validate, validate_budget
from .episode_preparation import prepare
from .funding import continuation
from .identity.access import PAID_OPERATIONS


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


def _start(store, config, body, *, available=None, quote_hash=None, quote_only=False):
    identity = uuid5(body.run_id, "web-start-production/1")
    payload = dict(expected_revision=0, reason="Generate episode requested by the user.")
    prepared = prepare(store, config, body, start_id=identity)

    def admit(tx):
        if prepared is None:
            raise Conflict("command_admission_changed")
        row = prepared.preview(tx, store) if quote_only else prepared.save(tx, store)
        validate(row, "run", payload, paid=config.enable_paid_actions)
        return row, prepared.preset, payload

    request_hash = digest(dict(start=body.model_dump(mode="json")))
    admission = Admission(request_hash, admit, available, quote_hash, quote_only)
    return store.enqueue(identity, body.run_id, "run", payload, admission=admission)


def quote_start(store, config, body):
    return _start(store, config, body, quote_only=True)


def start(store, config, body, *, available, quote_hash=None):
    _start(store, config, body, available=available, quote_hash=quote_hash)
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


def _budget_stop(store, journal, body):
    """Finish legacy accounting before any locks. Admission rechecks the revision."""
    with store.repo.database.read_transaction() as tx:
        store.authorize(tx, write=True, spend=True)
        current = journal.read(tx=tx)
        if current["revision"] != body.expected_revision or not budget_recovery.may_be_stopped(
            current["phase"], current["progress"].get("error_code")
        ):
            return current["revision"], None
        # Replays must remain available without the old provider request.
        # The locked admission checks the command's identity and original quote.
        if store.hosted and one(
            tx,
            "SELECT 1 FROM web_commands WHERE project_id=:p AND command_id=:id",
            p=store.project,
            id=body.command_id,
        ):
            return current["revision"], None
    return current["revision"], budget_recovery.describe(
        journal, current, include_retry_cost=store.hosted and body.operation == "continue_budget"
    )


def _command(store, config, identity, body, *, available=None, quote_hash=None, quote_only=False):
    if quote_only and body.operation not in PAID_OPERATIONS:
        raise ContractError("quote_not_applicable")
    request = body.model_dump(mode="json")
    # Preserve archived request hashes and fingerprints when no new delivery was authorized.
    for flag in ("retry_recognition", "retry_repair"):
        if not request.get(flag):
            request.pop(flag, None)
    payload = {k: v for k, v in request.items() if k not in ("command_id", "operation") and v is not None}
    journal = ProductionJournal(store.repo, store.project, identity)
    if body.operation in PRODUCTION_COMMANDS:
        revision, stop = _budget_stop(store, journal, body)

    def admit(tx):
        row = journal.read(tx=tx, lock=True)
        if body.operation in PRODUCTION_COMMANDS and row["revision"] != revision:
            raise Conflict("episode_changed_reload_before_action")
        native = payload
        if store.hosted:
            if body.max_total_usd is not None:
                raise ContractError("episode_budget_unavailable")
            if body.operation == "continue_budget":
                native = continuation.resolve(store.funding.policy, stop, payload)
        validate(row, body.operation, native, paid=config.enable_paid_actions, hosted=store.hosted)
        if body.operation in PRODUCTION_COMMANDS:
            validate_budget(stop, body.operation, native)
        preset = None
        if (
            store.hosted
            and body.operation in ("run", "resume")
            and row["phase"] == "research"
            and not store.funding.has_episode(tx, store.project, identity)
        ):
            preset = _preset(tx, store, config, identity)
        return row, preset, native

    request_hash = digest(dict(target=str(identity), command=request))
    return store.enqueue(
        body.command_id,
        identity,
        body.operation,
        payload,
        admission=Admission(request_hash, admit, available, quote_hash, quote_only),
    )


def quote_command(store, config, identity, body):
    return _command(store, config, identity, body, quote_only=True)


def submit_command(store, config, identity, body, *, available, quote_hash=None):
    job = _command(store, config, identity, body, available=available, quote_hash=quote_hash)
    return {k: job[k] for k in ("command_id", "status", "operation", "error_code")}
