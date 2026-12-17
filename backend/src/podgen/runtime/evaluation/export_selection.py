"""The exact attempt selection and immutable semantic outputs used by all export views."""

from itertools import batched
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter
from podgen.persistence.private_journal.archive_pages import authorize_attempts
from podgen.runtime.editorial.contracts import STAGES
from podgen.runtime.requests.source_tool_contract import applies, from_manifest


class ExportSelection:
    """Private input to staged rendering. Only the final verifier may release its files."""

    def __init__(self, journal, run_id, row, files):
        self.source = journal
        self.archive = ExecutionArchiveAdapter(journal.repo, journal.project, prefetch_bytes=True)
        self.run_id = run_id
        self.files = files
        self.manifest_ref = RuntimeRef(record_kind="context_assembly", record_id=row["manifest_id"])

        def check_run():
            if journal.run(run_id) is None:
                raise AccessDenied()

        files.check(check_run)
        self._remember = files.ledger(
            lambda rows: journal.authorize_many([RuntimeRef.model_validate(row) for row in rows])
        )
        self._remember([self.manifest_ref.model_dump(mode="json")])
        self.manifest_value = journal.manifest(run_id)
        self.stages = self.manifest_value.get("stages", STAGES)
        self.by_stage = journal.attempts_many(run_id, self.stages)
        self.attempt_rows = [row for stage in self.stages for row in self.by_stage[stage]]
        self.records = {self.manifest_ref: self.manifest_value}
        # At most one selected semantic output per stage (the journal bounds
        # the number of stages). Technical bodies never enter this collection.
        outputs = [
            RuntimeRef(record_kind="tool_execution", record_id=rows[-1]["output_record_id"])
            for rows in self.by_stage.values()
            if rows and rows[-1]["output_record_id"]
        ]
        for refs in batched(outputs, 64):
            self.records.update(zip(refs, self.read_many(refs), strict=True))
        attempts = files.ledger(
            lambda ids: authorize_attempts(
                journal.repo, journal.project, run_id, [UUID(value) for value in ids]
            )
        )
        attempts(str(row["invocation_id"]) for row in self.attempt_rows)
        self.turn_roots = self._turn_roots()

    def __getattr__(self, name):
        return getattr(self.source, name)

    def _turn_roots(self):
        tools = from_manifest(self.manifest_value)
        return [
            row["invocation_id"]
            for row in self.attempt_rows
            if row["operation_kind"] == "role" and applies(row["stage"], tools)
        ]

    def manifest(self, run_id):
        if run_id == self.run_id:
            return self.manifest_value
        row = self.source.run(run_id)
        if row is None:
            raise AccessDenied()
        return self.read(RuntimeRef(record_kind="context_assembly", record_id=row["manifest_id"]))

    def attempts_many(self, run_id, stages):
        stages = tuple(stages)
        if run_id == self.run_id and all(stage in self.by_stage for stage in stages):
            return {stage: self.by_stage[stage] for stage in stages}
        return self.source.attempts_many(run_id, stages)

    def attempts(self, run_id, stage):
        return self.attempts_many(run_id, [stage])[stage]

    def invocation(self, run_id, stage, attempt_index=None):
        if run_id != self.run_id or stage not in self.by_stage or attempt_index is not None:
            return self.source.invocation(run_id, stage, attempt_index)
        rows = self.by_stage[stage]
        return rows[-1] if rows else None

    def output(self, row):
        if not row["output_record_id"]:
            raise AccessDenied()
        return self.read(RuntimeRef(record_kind="tool_execution", record_id=row["output_record_id"]))

    def read(self, ref):
        return self.read_many([ref])[0]

    def read_many(self, references):
        refs = list(references)
        missing = list(dict.fromkeys(ref for ref in refs if ref not in self.records))
        found = {}
        if missing:
            found = dict(zip(missing, self.archive.read_many(missing), strict=True))
            self._remember(ref.model_dump(mode="json") for ref in missing)
        return [self.records[ref] if ref in self.records else found[ref] for ref in refs]
