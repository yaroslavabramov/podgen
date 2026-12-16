"""One full structural validation; immutable content bindings never cache access."""

from dataclasses import dataclass
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import json_text, one
from podgen.persistence.execution.inputs import publish_with_refresh
from podgen.persistence.read_authorization import read_connection

from .reading_decision import AuditedRecords
from .reading_workflow import outcome_ref, round_ref

VERSION = "validated-reading-outcome/1"


@dataclass(frozen=True)
class ValidatedOutcome:
    run_id: object
    outcome: dict
    binding: dict
    output_language: str = "ru"

    def authorize(self, journal):
        """Reuse immutable content only; obtain current access at this boundary."""
        with journal.read_operation():
            if _stored(journal, self.run_id) != self.binding:
                raise Conflict("validated_reading_outcome_binding_mismatch")
            if digest(self.outcome) != self.binding["records"][0]["sha256"]:
                raise Conflict("validated_reading_outcome_binding_mismatch")
            journal.authorize_many([RuntimeRef.model_validate(row["ref"]) for row in self.binding["records"]])


def _stored(journal, run_id):
    with read_connection(journal.repo) as tx:
        journal.authorize(tx)
        row = one(
            tx,
            """SELECT r.actor_id,r.manifest_id,v.binding FROM evaluation_writing_runs r
            LEFT JOIN writing_outcome_validations v ON v.project_id=r.project_id
              AND v.run_id=r.run_id AND v.validator_version=:v
            WHERE r.project_id=:p AND r.run_id=:r""",
            p=journal.project,
            r=run_id,
            v=VERSION,
        )
        if row and row["actor_id"] != journal.repo.actor_id:
            raise AccessDenied()
        if row and row["binding"] is not None:
            value = row["binding"]
            if (
                value.get("contract") != VERSION
                or value.get("run_id") != str(run_id)
                or len(value.get("records", [])) != 5
                or value["records"][1]["ref"]
                != RuntimeRef(record_kind="context_assembly", record_id=row["manifest_id"]).model_dump(
                    mode="json"
                )
            ):
                raise Conflict("validated_reading_outcome_binding_mismatch")
        return row["binding"] if row else None


def _validated(run_id, checked):
    outcome, manifest, script = checked.outcome, checked.manifest, checked.script
    refs = [RuntimeRef.model_validate(outcome["script_ref"])] + [
        RuntimeRef.model_validate(outcome["reading_refs"][role]) for role in ("reader", "fact")
    ]
    records = [outcome, manifest, script, checked.reader, checked.fact]
    all_refs = [outcome_ref(run_id), checked.manifest_ref, *refs]
    binding = dict(
        contract=VERSION,
        run_id=str(run_id),
        status=outcome["status"],
        records=[
            dict(ref=reference.model_dump(mode="json"), sha256=digest(record))
            for reference, record in zip(all_refs, records, strict=True)
        ],
    )
    if (
        outcome["run_id"] != str(run_id)
        or outcome["script_hash"] != digest(script["output"])
        or outcome["output"] != script["output"]
    ):
        raise Conflict("independent_final_script_mismatch")
    return ValidatedOutcome(run_id, outcome, binding, manifest.get("output_language", "ru"))


def _read_saved(journal, run_id, saved, outcome=None):
    refs = [RuntimeRef.model_validate(item["ref"]) for item in saved["records"]]
    if refs[0] != outcome_ref(run_id):
        raise Conflict("validated_reading_outcome_binding_mismatch")
    if outcome is None:
        outcome, manifest, script, reader, fact = journal.read_many(refs)
    else:
        journal.authorize_many([refs[0]])
        manifest, script, reader, fact = journal.read_many(refs[1:])
    result = _validated(run_id, AuditedRecords(outcome, refs[1], manifest, script, reader, fact))
    if result.binding != saved:
        raise Conflict("validated_reading_outcome_binding_mismatch")
    return result


def _save(tx, journal, validated):
    run_id, binding = validated.run_id, validated.binding
    row = one(
        tx,
        """INSERT INTO writing_outcome_validations
        SELECT :p,:r,:v,CAST(:b AS jsonb),now() FROM evaluation_writing_runs w
        WHERE w.project_id=:p AND w.run_id=:r AND w.actor_id=:actor AND w.manifest_id=:manifest
        ON CONFLICT DO NOTHING RETURNING run_id""",
        p=journal.project,
        r=run_id,
        v=VERSION,
        b=json_text(binding),
        actor=journal.repo.actor_id,
        manifest=RuntimeRef.model_validate(binding["records"][1]["ref"]).record_id,
    )
    if row is None and _stored(journal, run_id) != binding:
        raise Conflict("validated_reading_outcome_binding_mismatch")


def complete(journal, run_id, manifest, outcome, script, reports, terminal_round):
    """Commit the checked terminal round and its proof in the same publication.

    The live cycle has verified each commission, reading, rewrite and decision.
    The archive reader performs that work only when adopting an older outcome.
    """
    from podgen.persistence.runtime_records import append_runtime

    manifest_ref = RuntimeRef(record_kind="context_assembly", record_id=uuid5(run_id, "manifest"))
    checked = AuditedRecords(
        outcome, manifest_ref, manifest, script, reports["reader"].record, reports["fact"].record
    )
    validated = _validated(run_id, checked)

    def publish(tx):
        journal.authorize(tx)
        # Bind the exact four committed inputs under the publication fence.
        # A crossed or mutated handoff cannot mint a valid proof.
        inputs = validated.binding["records"][1:]
        records = journal.read_many([RuntimeRef.model_validate(row["ref"]) for row in inputs])
        if any(
            digest(actual) != expected["sha256"] for actual, expected in zip(records, inputs, strict=True)
        ):
            raise Conflict("validated_reading_outcome_binding_mismatch")
        ref = round_ref(run_id, terminal_round["index"])
        if outcome["rounds"][-1] != ref.model_dump(mode="json"):
            raise Conflict("independent_round_reading_mismatch")
        append_runtime(journal.repo, tx, journal.project, ref, terminal_round, "evaluator", replay=True)
        append_runtime(
            journal.repo, tx, journal.project, outcome_ref(run_id), outcome, "evaluator", replay=True
        )
        _save(tx, journal, validated)

    publish_with_refresh(journal.repo, journal.project, publish)
    return validated


def _certify(journal, run_id):
    """Adopt an older outcome after complete independent verification."""
    from .reading_audit_replay import audit_outcome

    # A separate lease also works inside the writer's existing run lease.
    with journal.lock(uuid5(run_id, VERSION)):
        with journal.read_operation():
            saved = _stored(journal, run_id)
            if saved is not None:
                return _read_saved(journal, run_id, saved)
        checked = audit_outcome(journal, run_id, read_validated)
        if checked is None:
            return None
        validated = _validated(run_id, checked)
        binding = validated.binding

        def publish(tx):
            journal.authorize(tx)
            journal.repo.authorize_project(tx, journal.project, write=True)
            journal.authorize_many([RuntimeRef.model_validate(row["ref"]) for row in binding["records"]])
            _save(tx, journal, validated)

        publish_with_refresh(journal.repo, journal.project, publish)
        return validated


def read_validated(journal, run_id):
    value = read_descriptor(journal, run_id)
    return value.outcome if value else None


def read_descriptor(journal, run_id, *, outcome=None):
    with journal.read_operation():
        saved = _stored(journal, run_id)
        if saved is not None:
            return _read_saved(journal, run_id, saved, outcome)
        with read_connection(journal.repo) as tx:
            journal.authorize(tx)
            exists = one(
                tx,
                "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=:r",
                p=journal.project,
                r=outcome_ref(run_id).record_id,
            )
        if not exists:
            return None
    return _certify(journal, run_id)
