"""SQL projection + immutable, evaluator-only full-payload records in WP-01 storage."""

import json
from contextlib import contextmanager
from uuid import UUID, uuid4, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import publish_with_refresh
from podgen.persistence.project_access import require_evaluation
from podgen.persistence.runtime_records import append_runtime
from podgen.persistence.session_locks import session_locks
from podgen.persistence.text_source import text_projections

from .attempts import validate_lineage
from .contracts import command_payload, run_manifest_ref


class EvaluationJournal:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project
        from .execution_session import ExecutionSession

        self.execution = ExecutionSession(repo, project)
        self.open_stages = {}
        from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter

        self.archive = ExecutionArchiveAdapter(repo, project)

    def runtime_graph(self):
        from podgen.persistence.runtime_graph import runtime_graph

        return runtime_graph(self.repo)

    def read_operation(self, *participants):
        from podgen.persistence.read_authorization import read_operation

        return read_operation(self.repo, *participants)

    def authorize(self, tx):
        require_evaluation(self.repo, tx, self.project)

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
        from .journal_completion import complete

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
            self.repo.append_runtime(self.project, ref, payload, "evaluator", replay=True)
        return ref

    def read(self, ref):
        return self.archive.read(ref)

    def authorize_many(self, references):
        return self.archive.authorize_many(references)

    def read_many(self, references):
        return self.archive.read_many(references)

    def event_metadata(self, roots, *, resume=None):
        from .history_metadata import stream

        return stream(self, roots, resume=resume)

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
            append_runtime(self.repo, tx, self.project, ref, manifest, "evaluator", replay=True)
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
        publish_with_refresh(self.repo, self.project, write)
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
        grouped = project_attempts_many(self.repo, self.project, run_id, stages)
        for stage, rows in grouped.items():
            validate_lineage(rows, stage)
        return grouped

    def invocation(self, run_id, stage, attempt_index=None):
        attempts = self.attempts(run_id, stage)
        return (
            next((row for row in attempts if row["attempt_index"] == attempt_index), None)
            if attempt_index is not None
            else (attempts[-1] if attempts else None)
        )

    def prepare(self, run_id, stage, body, context, **options):
        from .journal_attempts import prepare

        return prepare(self, run_id, stage, body, context, rows=self.attempts(run_id, stage), **options)

    def prepare_initial(self, run_id, stage, body, context):
        """The stage lookup found no attempts under the run lease. Commit still fences the head."""
        from .journal_attempts import prepare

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
        from .publication import Publication

        return Publication(self, invocation)

    def event_binding(self, invocation, data):
        return invocation, dict(data or {})

    def event(self, invocation, kind, *, reply=None, data=None):
        phase = self.publication(invocation)
        ref = phase.event(kind, reply=reply, data=data)
        phase.commit()
        return ref

    def last_response(self, invocation):
        for event in reversed(self.events(invocation)):
            if event["event_kind"] in ("provider_response", "source_tools_final_response"):
                ref = RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])
                record = self.read(ref)
                return self.read_blob(ref, BlobRef.model_validate(record["response_blob"]))
        return None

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
