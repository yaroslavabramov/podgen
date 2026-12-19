"""Persist writing attempts and read the private execution archive."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.domain.references import walk_values
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import query
from podgen.persistence.private_journal import access, metadata_access, state
from podgen.persistence.private_journal.contracts import Step
from podgen.persistence.private_journal.encoding import archive_value
from podgen.persistence.private_journal.inputs import bind, latest
from podgen.persistence.private_journal.objects import prepare as prepare_bytes
from podgen.persistence.private_journal.store import save
from podgen.persistence.project_access import require_private
from podgen.persistence.read_authorization import read_connection
from podgen.persistence.runtime_records import append_runtime
from podgen.persistence.session_locks import session_locks
from podgen.persistence.text_source import text_projections
from podgen.runtime.editorial.contracts import command_payload, run_manifest_ref
from podgen.runtime.editorial.turns import attempt_identity, validate_preparation


class WritingJournal:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project

        self.execution = ExecutionSession(repo, project)
        self.open_stages = {}
        from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter

        self.archive = ExecutionArchiveAdapter(repo, project)

    def read_operation(self, *participants):
        from podgen.persistence.read_authorization import read_operation

        return read_operation(self.repo, *participants)

    def authorize(self, tx):
        require_private(self.repo, tx, self.project)

    @contextmanager
    def lock(self, run_id):
        with session_locks(
            self.repo.database,
            [f"writing:{self.project}:{run_id}"],
            busy=Conflict("evaluation_run_busy"),
            authorize=self.authorize,
        ):
            try:
                with text_projections():
                    yield
            finally:
                self.open_stages.clear()
                self.execution.end_lease(run_id)

    def blob(self, data, media="application/json"):
        return self.blob_many([(data, media)])[0]

    def blob_many(self, values):
        from podgen.persistence.blob_batch import save_blobs

        return save_blobs(self.repo, self.project, values)

    def complete(self, payload, *, reference=None, response=None):
        """Return the descriptor committed atomically with this semantic output."""
        from podgen.runtime.editorial.turns import complete

        if reference is None:
            reference = RuntimeRef(
                record_kind="tool_execution", record_id=uuid5(UUID(payload["invocation_id"]), "output")
            )
        return complete(self, payload, reference, response)

    def record(self, payload, *, record_id=None, kind="tool_execution"):
        ref = RuntimeRef(record_kind=kind, record_id=record_id or uuid4())

        if payload.get("contract") in (
            "writing-evaluation-output-v1",
            "independent-reading-output/1",
            "writer-material-request/1",
        ):
            self.complete(payload, reference=ref)
        else:
            self.repo.append_runtime(self.project, ref, payload, "private", replay=True)
        return ref

    def read(self, ref):
        return self.archive.read(ref)

    def authorize_many(self, references):
        return self.archive.authorize_many(references)

    def read_many(self, references):
        return self.archive.read_many(references)

    def event_metadata(self, roots):

        return stream(self, roots)

    def read_blob(self, ref, blob):
        return self.archive.read_blob(ref, blob)

    def text_blob(self, ref, blob):
        from podgen.persistence.text_source import verified_text

        return verified_text(self.repo, self.project, ref, blob)

    def run(self, run_id):
        from podgen.persistence.private_journal.metadata_access import run
        from podgen.persistence.read_authorization import read_connection

        with read_connection(self.repo) as tx:
            return run(self.repo, tx, self.project, run_id)

    def manifest(self, run_id):
        with self.read_operation():
            row = self.run(run_id)
            if row is None:
                raise AccessDenied()
            # The run FK identifies a runtime record, never a private execution alias.
            ref = RuntimeRef(record_kind="context_assembly", record_id=row["manifest_id"])
            return self.repo.get_runtime(self.project, ref)

    def create_run(self, command, manifest):
        fingerprint = digest(command_payload(command))
        previous = self.run(command.run_id)
        if previous:
            if previous["input_fingerprint"] != fingerprint:
                raise Conflict("run_id_reused_with_different_input")
            return self.manifest(command.run_id)
        ref = run_manifest_ref(command.run_id)

        def write(tx):
            self.authorize(tx)
            append_runtime(self.repo, tx, self.project, ref, manifest, "private", replay=True)
            query(
                tx,
                """INSERT INTO evaluation_writing_runs(project_id,run_id,actor_id,input_fingerprint,manifest_id,status)
                        VALUES(:p,:r,:a,:fp,:m,'prepared')""",
                p=self.project,
                r=command.run_id,
                a=self.repo.actor_id,
                fp=fingerprint,
                m=ref.record_id,
            )

        # A new manifest can reuse private accepted plan/script outputs whose
        # disposable input expansion predates the new blob. Refresh outside
        # the failed snapshot using the existing input owner's bounded retry.
        archive_write(self.repo, self.project, write)
        return manifest

    def status(self, run_id, status, failure=None):
        with self.repo.database.transaction() as tx:
            self.authorize(tx)
            query(
                tx,
                "UPDATE evaluation_writing_runs SET status=:s,failure_code=:f WHERE project_id=:p AND run_id=:r",
                p=self.project,
                r=run_id,
                s=status,
                f=failure,
            )

    def attempts(self, run_id, stage):
        return self.attempts_many(run_id, [stage])[stage]

    def attempts_many(self, run_id, stages):
        from podgen.domain.errors import ContractError
        from podgen.persistence.private_journal.attempt_projection import project_attempts_many

        stages = tuple(dict.fromkeys(stages))
        if len(stages) > 64:
            raise ContractError("stage_read_batch_too_large")
        return project_attempts_many(self.repo, self.project, run_id, stages)

    def invocation(self, run_id, stage, attempt_index=None):
        attempts = self.attempts(run_id, stage)
        return (
            next((row for row in attempts if row["attempt_index"] == attempt_index), None)
            if attempt_index is not None
            else (attempts[-1] if attempts else None)
        )

    def prepare(self, run_id, stage, body, context, **options):

        return prepare(self, run_id, stage, body, context, rows=self.attempts(run_id, stage), **options)

    def prepare_initial(self, run_id, stage, body, context):
        """The stage lookup found no attempts under the run lease. Commit still fences the head."""

        return prepare(self, run_id, stage, body, context, rows=())

    def request_record(self, invocation):
        """Use the frozen envelope for a first dispatch. Resume reads the archive."""
        record = self.execution.issued_record(invocation)
        if record is not None:
            return record
        return self.read(RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"]))

    def request(self, invocation):
        return self.request_snapshot(invocation)[0]

    def request_snapshot(self, invocation):
        """Read the exact request and its envelope together for one replay."""
        ref = RuntimeRef(record_kind="tool_execution", record_id=invocation["request_record_id"])

        with self.read_operation():
            record = self.read(ref)
            return json.loads(self.read_blob(ref, BlobRef.model_validate(record["request_blob"]))), record

    def publication(self, invocation):
        from podgen.runtime.editorial.turns import Publication

        return Publication(self, invocation)

    def event_binding(self, invocation, data):
        return invocation, dict(data or {})

    def event(self, invocation, kind, *, reply=None, data=None):
        phase = self.publication(invocation)
        ref = phase.event(kind, reply=reply, data=data)
        phase.commit()
        return ref

    def last_response(self, invocation):
        identity = invocation.get("response_record_id")
        if identity is None:
            return None
        ref = RuntimeRef(record_kind="tool_execution", record_id=identity)
        with self.read_operation():
            record = self.read(ref)
            return self.read_blob(ref, BlobRef.model_validate(record["response_blob"]))

    def transition(self, invocation, status, **fields):
        if (
            status == invocation["status"]
            and all(
                invocation.get({"provider_id": "provider_response_id"}.get(key, key)) == value
                for key, value in fields.items()
                if key != "output_ref"
            )
            and "output_ref" not in fields
        ):
            return dict(invocation)
        if status == "completed" and fields.get("output_ref") is not None:
            current = self.invocation(
                invocation["run_id"], invocation["stage"], invocation.get("attempt_index", 0)
            )
            if (
                current
                and current["status"] == "completed"
                and current["output_record_id"] == fields["output_ref"].record_id
            ):
                return current
        phase = self.publication(invocation)
        phase.transition(status, **fields)
        return phase.commit()

    def output(self, invocation):
        if not invocation["output_record_id"]:
            raise AccessDenied()
        return self.read(RuntimeRef(record_kind="tool_execution", record_id=invocation["output_record_id"]))

    def events(self, invocation):
        from podgen.persistence.private_journal.state import events

        return events(self, invocation)

    def events_for_turn(self, invocation, turn_index):
        from podgen.persistence.private_journal.state import events

        return events(self, invocation, turn_index=turn_index)


def prepare(
    journal,
    run_id,
    stage,
    body,
    context,
    *,
    rows,
    attempt_index=0,
    parent_invocation_id=None,
    attempt_kind=None,
    operation_kind=None,
    authorization=None,
):
    existing = next((row for row in rows if row["attempt_index"] == attempt_index), None)
    if existing:
        return existing
    attempt_kind = attempt_kind or ("anchor_repair" if attempt_index else "role")
    operation_kind = operation_kind or ("anchor_repair" if attempt_kind == "anchor_repair" else "role")
    parent = validate_preparation(
        rows, stage, attempt_index, attempt_kind, operation_kind, parent_invocation_id
    )
    identity = attempt_identity(run_id, stage, attempt_index, attempt_kind, parent)
    raw = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    obj = prepare_bytes(raw, journal.project)
    parent_ref = (
        RuntimeRef(record_kind="tool_execution", record_id=parent["request_record_id"]) if parent else None
    )
    bound = journal.execution.prepare_context(
        run_id,
        dict(
            context=context,
            authorization=authorization,
            parent_request_ref=parent_ref.model_dump(mode="json") if parent_ref else None,
        ),
    )
    ref = RuntimeRef(record_kind="tool_execution", record_id=uuid5(identity, "request"))
    request = dict(
        contract="model-request-v1",
        journal_version="execution-journal/3",
        invocation_id=str(identity),
        run_id=str(run_id),
        stage=stage,
        request_blob=obj.reference.model_dump(mode="json"),
        request_hash=obj.reference.sha256,
        context=context,
        attempt_kind=attempt_kind,
        operation_kind=operation_kind,
        parent_request_ref=RuntimeRef(
            record_kind="tool_execution", record_id=parent["request_record_id"]
        ).model_dump(mode="json")
        if parent
        else None,
        authorization=authorization,
    )
    # Freeze the request so a caller cannot mutate the first dispatch after commit.
    request = archive_value(request)
    invocation = dict(
        project_id=journal.project,
        run_id=run_id,
        invocation_id=identity,
        stage=stage,
        status="prepared",
        request_record_id=ref.record_id,
        attempt_index=attempt_index,
        parent_invocation_id=parent_invocation_id,
        attempt_kind=attempt_kind,
        operation_kind=operation_kind,
        provider_response_id=None,
        input_tokens=None,
        output_tokens=None,
        output_record_id=None,
    )
    step = Step(
        run_id=run_id,
        attempt_id=identity,
        last_input_id=bound,
        kind="attempt_prepared",
        attempt=invocation,
        objects=(obj,),
        views=(dict(record_id=str(ref.record_id), record_kind=ref.record_kind, payload=request),),
    )
    save(journal, step)
    journal.execution.issued(invocation, raw, request)
    return invocation


class ExecutionSession:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project
        self.last_input = {}
        self._issued = None
        self._inputs = {}
        self._head_run, self._head = None, None

    def prepare(self, run_id, *, evaluation=(), generation=()):
        seen = self._inputs.setdefault(run_id, set())
        additions = {
            (purpose, ref)
            for purpose, refs in (("evaluation", evaluation), ("generation", generation))
            for ref in refs
        } - seen
        if not additions:
            if run_id not in self.last_input:
                with read_connection(self.repo) as tx:
                    current = latest(tx, self.project, run_id)
                if current is not None:
                    self.last_input[run_id] = current
            if run_id in self.last_input:
                return self.last_input[run_id]

        bound = bind(
            self.repo,
            self.project,
            run_id,
            generation={ref for purpose, ref in additions if purpose == "generation"},
            evaluation={ref for purpose, ref in additions if purpose == "evaluation"},
        )
        self.last_input[run_id] = bound
        seen.update(additions)
        return bound

    def admit_sources(self, run_id, admissions, *, documents=(), generation=(), evaluation=()):
        from podgen.domain.contracts.common import RuntimeRef
        from podgen.domain.errors import Conflict
        from podgen.persistence.text_source import VerifiedText

        refs = list(evaluation)
        for admission in admissions:
            ref = admission.catalog.get("admission_ref")
            if ref is None:
                raise Conflict("runtime_admission_reference_missing")
            refs.append(RuntimeRef.model_validate(ref))
        self.prepare(run_id, generation=generation, evaluation=refs)
        for item in (*documents, *admissions):
            if isinstance(item.text, VerifiedText):
                item.text.bind_execution(self, run_id)

    def prepare_context(self, run_id, context):
        refs = list(dict.fromkeys(ref for _, _, ref in walk_values(context)))
        if run_manifest_ref(run_id) in refs:
            # The manifest already contributes these exact bindings. The checkpoint
            # rejects a substituted prompt/profile instead of admitting it as a new input.
            refs = [
                ref
                for ref in refs
                if not isinstance(ref, ArtifactRef) or ref.kind not in {"ModelProfile", "PromptDefinition"}
            ]
        return self.prepare(run_id, evaluation=refs)

    def current_head(self, run_id):
        if self._head_run != run_id:
            self._head_run, self._head = run_id, state.head(self.repo, self.project, run_id)
        return self._head

    def issued(self, row, body, record):
        """Hand off only a newly committed role, with its exact request bytes."""
        if not row["attempt_index"] and row["attempt_kind"] == "role":
            self._issued = dict(row), body, record

    def issued_record(self, row):
        """Return only the frozen request envelope when validating context."""
        if self._issued is None or self._issued[0] != row:
            return None
        from copy import deepcopy

        return deepcopy(self._issued[2])

    def issued_request(self, row):
        """Inspect exactly what the first dispatch will send, without consuming it."""
        record = self.issued_record(row)
        if record is not None:
            return json.loads(self._issued[1]), record
        return None

    def take_first_start(self, row):
        """Consume once. Resume, retries and subsequent commits read the archive.

        This transports content only. The dispatch checkpoint still checks
        the request owner and withdrawals before sending.
        """
        issued, self._issued = self._issued, None
        if issued is None or issued[0] != row:
            return None
        return json.loads(issued[1]), issued[2]

    def end_lease(self, run_id):
        if self._issued is not None and self._issued[0]["run_id"] == run_id:
            self._issued = None

    def invalidate(self):
        self._issued = None
        self._head_run, self._head = None, None

    def authorize_inputs(self, run_id):
        from podgen.persistence.execution.live import authorize
        from podgen.persistence.read_authorization import read_connection

        with read_connection(self.repo) as tx:
            return authorize(self.repo, tx, self.project, self.last_input[run_id])

    def publish(self, operation):
        return archive_write(self.repo, self.project, operation)


FIELDS = {
    "source_context_deferred_exchange": (),
    "source_web_search": ("turn_index",),
    "source_context_segment": ("next_turn", "checkpoint_call_index"),
    "source_tool_call": ("turn_index", "call_index", "call_id", "name"),
    "source_tool_result": ("turn_index", "call_index", "call_id", "name"),
    "source_structured_material_request": ("turn_index", "request_hash"),
}


@dataclass(frozen=True)
class EventMetadata:
    reference: RuntimeRef
    kind: str
    invocation_id: str
    data: dict
    receipt_ids: tuple[str, ...] = ()


def project(reference, kind, invocation_id, data):
    result = data.get("result", {}) if kind == "source_tool_result" else {}
    receipts = tuple(result[field]["read_id"] for field in ("passage", "material_passage") if field in result)
    compact = {key: data[key] for key in FIELDS.get(kind, ()) if key in data}
    if kind == "source_tool_result" and data.get("name") == "search_sources":
        from podgen.writing.research_materials.fact_navigation import VERSION

        delivery = data.get("search_delivery_identity") or {}
        if delivery.get("contract") == VERSION:
            compact["shown_search_passages"] = delivery["passages"]
    return EventMetadata(
        reference,
        kind,
        str(invocation_id),
        compact,
        receipts,
    )


def from_record(reference, record):
    return project(reference, record["event_kind"], record["invocation_id"], record["data"])


def stream(journal, roots):
    """Restore only the fields needed by the editorial history."""

    fields = {field for values in FIELDS.values() for field in values}
    for root in roots:
        for reference, kind, record in records(journal, root, fields, FIELDS):
            if (
                record["event_kind"] != kind
                or record["invocation_id"] != str(root["invocation_id"])
                or record["request_ref"]["record_id"] != str(root["request_record_id"])
            ):
                raise Conflict("research_history_event_binding_changed")
            metadata = from_record(reference, record)
            yield metadata


BATCH = 64


def _private_projection(fields):
    # Names come exclusively from the versioned control projection in this module's caller.
    values = ",".join(f"'{name}',c.payload->'data'->'{name}'" for name in sorted(fields))
    receipts = ",".join(
        f"'{name}',CASE WHEN c.payload->'data'->'result'->'{name}'->>'read_id' IS NOT NULL "
        f"THEN jsonb_build_object('read_id',c.payload->'data'->'result'->'{name}'->'read_id') END"
        for name in ("passage", "material_passage")
    )
    return f"""jsonb_build_object('event_kind',c.event_kind,
            'invocation_id',c.payload->'invocation_id','request_ref',c.payload->'request_ref',
            'data',jsonb_strip_nulls(jsonb_build_object({values},
                'result',jsonb_strip_nulls(jsonb_build_object({receipts})),
                'search_delivery_identity',c.payload->'data'->'search_delivery_identity'))) AS record"""


def records(journal, root, fields, kinds):
    projection = _private_projection(fields)
    repo, project = journal.repo, journal.project
    cursor, position, end = 0, -1, None
    while True:
        with read_connection(repo) as tx:
            rows = metadata_access.read_entries(
                repo,
                tx,
                project,
                f"""e.run_id,e.last_input_id,e.revision,c.record_kind,c.record_id,c.event_kind,c.position,
                    COALESCE(CAST(:end AS bigint), (SELECT max(revision) FROM execution_entries
                        WHERE project_id=:p AND run_id=:r AND attempt_id=:a)) AS last_revision,
                    {projection}""",
                """e.run_id=:r AND e.attempt_id=:a AND (e.revision,c.position)>(:cursor,:position)
                AND (CAST(:end AS bigint) IS NULL OR e.revision<=:end) AND c.event_kind=ANY(CAST(:kinds AS text[]))
                ORDER BY e.revision,c.position LIMIT :batch""",
                r=root["run_id"],
                a=root["invocation_id"],
                cursor=cursor,
                position=position,
                end=end,
                batch=BATCH,
                kinds=list(kinds),
            )
            if not rows:
                access.run_access(repo, tx, project, root["run_id"])
                return
        end = rows[0]["last_revision"]
        for row in rows:
            yield (
                RuntimeRef(record_id=row["record_id"], record_kind=row["record_kind"]),
                row["event_kind"],
                row["record"],
            )
        if len(rows) < BATCH:
            return
        cursor, position = rows[-1]["revision"], rows[-1]["position"]
