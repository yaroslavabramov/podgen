"""Audio state is derived from immutable WP-01 records; no writing-run impersonation."""

from contextlib import contextmanager
from uuid import uuid4, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.blob_batch import save_blobs
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import publish_with_refresh
from podgen.persistence.project_access import require_evaluation
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.runtime_graph import runtime_graph
from podgen.persistence.runtime_publication import MAX_RECORDS, append_evaluation_batch
from podgen.persistence.runtime_reads import read_many
from podgen.persistence.session_locks import session_locks


def record_id(run_id, key):
    return uuid5(run_id, "audio:" + key)


class AudioJournal:
    batch_size = MAX_RECORDS

    def __init__(self, repo, project, run_id):
        self.repo, self.project, self.run_id = repo, project, run_id

    def ref(self, key):
        return RuntimeRef(record_kind="tool_execution", record_id=record_id(self.run_id, key))

    def get(self, key):
        return self.get_many([key])[0]

    def read_operation(self):
        return read_operation(self.repo)

    def authorize(self, tx):
        require_evaluation(self.repo, tx, self.project)

    def read(self, ref):
        return self.read_many((ref,))[0]

    def read_many(self, refs):
        """Audio records are immutable runtime roots, never private writing aliases."""
        refs = tuple(refs)
        values = read_many(self.repo, self.project, refs, evaluation=True)
        return [values[ref] for ref in refs]

    def get_many(self, keys):
        references = tuple(self.ref(key) for key in keys)
        if len(references) > self.batch_size:
            raise ContractError("audio_read_batch_too_large")
        found = read_many(self.repo, self.project, references, existing_only=True, evaluation=True)
        return [found.get(ref) for ref in references]

    def record(self, value, *, ref=None):
        ref = ref or RuntimeRef(record_kind="tool_execution", record_id=uuid4())
        self.repo.append_runtime(self.project, ref, value, "evaluator", replay=True)
        return ref

    def put(self, key, value):
        return self.record(value, ref=self.ref(key))

    def put_many(self, entries):
        """Commit one ordered set of related, replayable records under a fresh project lock."""
        publish_with_refresh(self.repo, self.project, lambda tx: self._append(tx, entries))

    def put_intent(self, key, value, *, preceding):
        """A repeated claim is valid. Only a new intent permits a provider call."""
        from podgen.domain.dispatch import record_intent_insert

        def write(tx):
            records = [(self.ref(name), item, True) for name, item in preceding.items()]
            records.append((self.ref(key), value, False))
            append_evaluation_batch(self.repo, tx, self.project, records)
            record_intent_insert(tx)

        publish_with_refresh(self.repo, self.project, write)

    def put_media(self, values, build):
        """Stage bytes once. The SQL-only builder may run again with the winning blob references."""

        def write(tx, refs):
            entries = build([ref.model_dump(mode="json") for ref in refs])
            self._append(tx, entries)
            return entries

        return save_blobs(self.repo, self.project, values, publish=write)

    def _append(self, tx, entries):
        records = [(self.ref(key), value, True) for key, value in entries.items()]
        append_evaluation_batch(self.repo, tx, self.project, records)

    def attempt_keys(self, cells):
        from .sample_delivery import prefix

        result = {cell["cell_id"]: [] for cell in cells}
        sources = [RuntimeRef.model_validate(cell["source_ref"]).record_id for cell in cells]
        with read_connection(self.repo) as tx:
            self.authorize(tx)
            rows = list(
                query(
                    tx,
                    """SELECT DISTINCT r.record_id,r.payload->>'cell_id' AS cell_id,
                (r.payload->>'take')::integer AS take
                FROM runtime_runtime_refs edge JOIN runtime_records r USING(project_id,record_id)
                WHERE edge.project_id=:p AND edge.target_record_id=ANY(CAST(:sources AS uuid[]))
                  AND r.payload->>'contract'='audio-attempt/1'
                  AND r.payload->>'cell_id'=ANY(CAST(:cells AS text[]))
                ORDER BY cell_id,take""",
                    p=self.project,
                    sources=sources,
                    cells=list(result),
                ).mappings()
            )
        for row in rows:
            key = prefix(row["cell_id"], row["take"])
            if row["take"] != len(result[row["cell_id"]]) + 1:
                raise ContractError("audio_attempt_sequence_mismatch")
            if row["record_id"] != self.ref(key + ":prepared").record_id:
                raise ContractError("audio_attempt_archive_binding_mismatch")
            result[row["cell_id"]].append(key)
        return result

    def processing_keys(self, attempt_keys):
        receipts = {self.ref(key + ":receipt").record_id: key for key in attempt_keys}
        grouped = {key: set() for key in attempt_keys}
        with read_connection(self.repo) as tx:
            self.authorize(tx)
            rows = list(
                query(
                    tx,
                    """SELECT edge.target_record_id,r.record_id
                FROM runtime_runtime_refs edge JOIN runtime_records r USING(project_id,record_id)
                WHERE edge.project_id=:p AND edge.target_record_id=ANY(CAST(:receipts AS uuid[]))
                  AND r.payload->>'contract'='audio-processing-attempt/1'""",
                    p=self.project,
                    receipts=list(receipts),
                ).mappings()
            )
        for row in rows:
            grouped[receipts[row["target_record_id"]]].add(row["record_id"])
        result = {}
        for key, identities in grouped.items():
            keys = [key, *[f"{key}:reprocess:{index}" for index in range(1, len(identities))]]
            if identities and {self.ref(value + ":processing").record_id for value in keys} != identities:
                raise ContractError("audio_processing_archive_binding_mismatch")
            result[key] = keys
        return result

    def blob(self, body, media):
        return self.blob_many([(body, media)])[0]

    def blob_many(self, values):
        return [ref.model_dump(mode="json") for ref in save_blobs(self.repo, self.project, values)]

    def read_blob(self, ref, blob):
        return self.repo.read_runtime_blob(self.project, ref, blob)

    def bytes(self, key, blob):
        from podgen.domain.contracts.common import BlobRef

        return self.repo.read_runtime_blob(self.project, self.ref(key), BlobRef.model_validate(blob))

    @contextmanager
    def lock(self):
        with (
            session_locks(
                self.repo.database,
                [f"audio:{self.project}:{self.run_id}"],
                busy=Conflict("audio_run_busy"),
                authorize=self.authorize,
            ),
            runtime_graph(self.repo),
        ):
            yield
