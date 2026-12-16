"""A read-only status request produces one atomic pair of archive records."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.domain.references import walk_values
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import json_text, one
from podgen.persistence.project_access import LOCK_MEMBER, WRITE_ROLES
from podgen.persistence.runtime_controls import CONTROL_SCOPE, controls

from .projection import CONTRACT


@dataclass(frozen=True)
class Observation:
    previous: dict
    manifest: dict
    approval: dict
    previous_blob: BlobRef


def _read(journal, tx, cursor):
    """Read the exact approved request and latest live binding, never an HTTP body."""
    refs = [journal.ref(k) for k in ("manifest", "approval", cursor + ":intent", cursor + ":receipt")]
    row = one(
        tx,
        f"""WITH {CONTROL_SCOPE}
        SELECT h.projection, m.payload AS manifest,a.payload AS approval,
               r.payload->'raw_response_blob' AS previous_blob, pg_try_advisory_lock(hashtextextended(:lock_key,0)) AS held
        FROM hosted_research_heads h
        JOIN runtime_records m ON m.project_id=h.project_id AND m.record_id=h.manifest_record_id
        JOIN runtime_records a ON a.project_id=h.project_id AND a.record_id=:approval
        JOIN runtime_records r ON r.project_id=h.project_id AND r.record_id=:receipt
        WHERE h.project_id=:p AND h.run_id=:run AND h.manifest_record_id=:manifest
            AND h.projection->>'contract'=:contract AND h.projection #>> '{{current,key}}'=:cursor
            AND h.projection #>> '{{last_exchange,key}}'=:cursor
            AND (SELECT allowed FROM complete)
            AND EXISTS(SELECT FROM project_members m WHERE m.project_id=:p AND m.actor_id=:actor
                       AND m.role=ANY(:writers))""",
        p=journal.project,
        run=journal.run_id,
        controls=controls(refs),
        cursor=cursor,
        contract=CONTRACT,
        actor=journal.repo.actor_id,
        writers=list(WRITE_ROLES),
        lock_key=journal.lock_key,
        manifest=refs[0].record_id,
        approval=refs[1].record_id,
        receipt=refs[3].record_id,
    )
    return row


@contextmanager
def reservation(journal, cursor, authorize):
    """Hold the same advisory lock as manual actions. No transaction spans the GET."""
    with journal.repo.database.engine.connect() as tx:
        held = False
        try:
            with tx.begin():
                try:
                    row = _read(journal, tx, cursor)
                except BaseException:
                    # The server may have acquired a session lock before the
                    # client failed to decode the row. Never pool that session.
                    tx.invalidate()
                    raise
                if row:
                    held = row["held"]
                    if not held:
                        raise Conflict("hosted_research_run_busy")
                    # A previous writer can release the lock during the first SELECT.
                    # Read the authoritative queue and cursor again after acquiring it.
                    authorize(tx)
            yield (
                Observation(
                    row["projection"],
                    row["manifest"],
                    row["approval"],
                    BlobRef.model_validate(row["previous_blob"]),
                )
                if row
                else None
            )
        finally:
            if held and not tx.invalidated:
                try:
                    with tx.begin():
                        one(tx, "SELECT pg_advisory_unlock(hashtextextended(:key,0))", key=journal.lock_key)
                except BaseException:
                    tx.invalidate()
                    raise


def _append(journal, tx, exchange, receipt, previous, updated, *, existing):
    """Append both halves against the original cursor. Never overwrite a stale head."""
    intent_id = journal.ref(exchange.key + ":intent").record_id
    receipt_id = journal.ref(exchange.key + ":receipt").record_id
    # SQL below validates a closed, typed set. HTTP headers can never smuggle
    # new graph edges across that boundary.
    permitted = {journal.ref(exchange.key + ":intent")}
    if receipt["raw_response_blob"]:
        permitted.add(BlobRef.model_validate(receipt["raw_response_blob"]))
    if any(ref not in permitted for _, _, ref in walk_values(receipt)):
        raise ContractError("hosted_research_invalid_receipt_body")
    roots = [journal.ref("manifest"), journal.ref("approval")]
    roots.extend(journal.ref(previous["current"]["key"] + suffix) for suffix in (":intent", ":receipt"))
    gate = LOCK_MEMBER + "," if existing else ""
    allowed = "AND EXISTS (SELECT FROM member WHERE role=ANY(:writers))" if existing else ""
    row = one(
        tx,
        f"""WITH {gate} {CONTROL_SCOPE}, moved AS (
            UPDATE hosted_research_heads SET revision=:next,projection=CAST(:head AS jsonb)
            WHERE project_id=:p AND run_id=:run AND revision=:previous
              AND manifest_record_id=:manifest AND (SELECT allowed FROM complete) {allowed}
            RETURNING project_id
        ), added AS (
            INSERT INTO runtime_records(project_id,record_id,record_kind,payload,audience)
            SELECT project_id,record_id,'tool_execution',payload,'project'
            FROM moved CROSS JOIN (VALUES
                (CAST(:iid AS uuid),CAST(:intent AS json)),
                (CAST(:rid AS uuid),CAST(:receipt AS json))) AS pair(record_id,payload)
            RETURNING record_id
        ) SELECT (SELECT allowed FROM complete) AS allowed,
            {("(SELECT role FROM member)" if existing else "NULL")} AS role,
            (SELECT count(*) FROM added) AS written""",
        p=journal.project,
        actor=journal.repo.actor_id,
        writers=list(WRITE_ROLES),
        run=journal.run_id,
        manifest=roots[0].record_id,
        controls=controls(roots),
        previous=previous["revision"],
        next=updated["revision"],
        head=json_text(updated),
        iid=intent_id,
        rid=receipt_id,
        intent=json_text(exchange.intent),
        receipt=json_text(receipt),
    )
    if existing:
        journal.repo._require_role(row["role"], write=True)
    if not row["allowed"]:
        raise AccessDenied()
    if row["written"] != 2:
        raise Conflict("hosted_research_head_changed")
    return dict(role=row["role"]), None


def capture(journal, observation, exchange, receipt, updated, body, fee):
    """Already registered content can reuse its immutable binding under a fresh gate."""
    from podgen.persistence.blob_publication import publish_staged

    previous = observation.previous
    repo = journal.for_generation().repo
    old = observation.previous_blob
    if body and not fee and len(body) == old.byte_length and sha256(body).hexdigest() == old.sha256:
        payload = dict(receipt, raw_response_blob=old.model_dump(mode="json"))

        def acquire(tx):
            return _append(journal, tx, exchange, payload, previous, updated, existing=True)

        return archive_write(repo, journal.project, lambda tx, result: result, acquire=acquire)

    def write(tx, refs=()):
        repo.authorize_project(tx, journal.project, write=True)
        payload = dict(receipt, raw_response_blob=refs[0].model_dump(mode="json")) if refs else receipt
        _append(journal, tx, exchange, payload, previous, updated, existing=False)
        if fee is not None:
            from podgen.persistence.runtime_records import append_runtime

            append_runtime(repo, tx, journal.project, journal.ref("agent-fee"), fee, replay=True)

    if not body:
        return archive_write(repo, journal.project, write)
    with repo.objects.stage(journal.project, BytesIO(body), "application/json") as staged:
        return publish_staged(repo, journal.project, [staged], publish=write)
