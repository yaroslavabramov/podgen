"""One transaction for identity, revision, price, credit hold and durable command."""

from dataclasses import dataclass
from typing import Callable
from uuid import UUID

from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.persistence.database import json_text, one, query

from .funding import episode_purchase, repairs
from .identity.access import PAID_OPERATIONS


@dataclass(frozen=True)
class Action:
    command_id: UUID
    run_id: UUID
    operation: str
    payload: dict

    @property
    def fingerprint(self):
        return digest(dict(run_id=str(self.run_id), operation=self.operation, payload=self.payload))


@dataclass(frozen=True)
class Admission:
    request_hash: str
    prepare: Callable
    available: Callable | None
    quote_hash: str | None = None
    quote_only: bool = False


def _replay(tx, store, action, admission, previous):
    if (
        previous["actor_id"] != store.repo.actor_id
        or previous["initiator_id"] != store.initiator_id
        or previous["grant_revision"] != store.grant_revision
        or previous["fingerprint"] != action.fingerprint
        or previous["request_hash"] is not None
        and (not admission or previous["request_hash"] != admission.request_hash)
    ):
        raise Conflict("command_id_reused_with_different_input")
    if store.hosted and action.operation in PAID_OPERATIONS:
        quote = store.funding.replay(
            tx,
            previous,
            initiator_id=store.initiator_id,
            grant_revision=store.grant_revision,
            request_hash=admission.request_hash,
            quote_hash=admission.quote_hash,
        )
        if admission.quote_only:
            return quote
    return dict(previous)


def lock_run(tx, project, run_id):
    query(tx, "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))", key=f"web-command:{project}:{run_id}")


def admit(store, action, admission):
    paid = action.operation in PAID_OPERATIONS
    if store.hosted:
        if not admission or not (paid or action.operation == "accept"):
            raise PermissionError
        if paid and not admission.quote_only and not admission.quote_hash:
            raise Conflict("quote_required")
    with store.repo.database.transaction() as tx:
        store.authorize(tx, write=True, spend=paid)
        # Serialize both axes. A reused command ID may name a different run.
        lock_run(tx, store.project, action.run_id)
        query(
            tx,
            "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
            key=f"web-action:{store.project}:{action.command_id}",
        )
        previous = one(
            tx,
            "SELECT * FROM web_commands WHERE project_id=:p AND command_id=:id",
            p=store.project,
            id=action.command_id,
        )
        if previous:
            return _replay(tx, store, action, admission, previous)
        if one(
            tx,
            """SELECT 1 FROM web_commands WHERE project_id=:p AND run_id=:r
                AND status IN ('queued','running')""",
            p=store.project,
            r=action.run_id,
        ):
            raise Conflict("episode_command_already_pending")
        admission_id = None
        # A hosted budget continuation has a server-selected execution limit.
        # Match replays against the original action and persist its quoted limit
        # in the worker payload. Never reprice an accepted command on retry.
        native = action.payload
        if admission:
            row, preset, native = admission.prepare(tx)
            if not admission.quote_only and not admission.available(store, tx=tx, paid=paid):
                raise Conflict("worker_unavailable")
            if store.hosted and paid:
                purchase = episode_purchase(
                    store,
                    action.command_id,
                    action.operation,
                    native,
                    row,
                    request_hash=admission.request_hash,
                    preset=preset,
                )
                if purchase.service == "repair":
                    purchase, native = repairs.resolve(tx, purchase, row["progress"], native)
                if admission.quote_only:
                    return store.funding.quote(tx, purchase)
                admission_id = store.funding.reserve(tx, purchase, admission.quote_hash)
            elif admission.quote_only:
                raise Conflict("quote_not_applicable")
        # The latest command for the player and pause guard must follow
        # admission order, even when this transaction waited on another writer.
        return dict(
            one(
                tx,
                """INSERT INTO web_commands
            (project_id,command_id,actor_id,run_id,operation,payload,fingerprint,initiator_id,grant_revision,
             request_hash,admission_id,created_at)
            VALUES (:p,:id,:actor,:run,:operation,CAST(:payload AS jsonb),:hash,:user,:grant,:request,
                    :admission,clock_timestamp())
            RETURNING *""",
                p=store.project,
                id=action.command_id,
                actor=store.repo.actor_id,
                run=action.run_id,
                operation=action.operation,
                payload=json_text(native),
                hash=action.fingerprint,
                user=store.initiator_id,
                grant=store.grant_revision,
                request=admission.request_hash if admission else None,
                admission=admission_id,
            )
        )
