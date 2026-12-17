"""One run's prepared inputs and request references; no permission cache."""

import json

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.references import walk_values
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one
from podgen.persistence.execution.inputs import InputRoot, bind, latest
from podgen.persistence.private_journal import metadata_access, state
from podgen.persistence.private_journal.lineage import lineage
from podgen.persistence.read_authorization import read_connection
from podgen.runtime.editorial.contracts import run_manifest_ref


class ExecutionSession:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project
        self.sets = {}
        self._physical = None
        self._issued = None
        self._inputs = {}
        self._head_run, self._head = None, None

    def prepare(self, run_id, *, evaluation=(), generation=()):
        known = self.sets.get(run_id)
        existing = self._inputs.get(run_id, set())
        roots = [
            dict(purpose=purpose, ref=ref.model_dump(mode="json"))
            for purpose, refs in (("evaluation", evaluation), ("generation", generation))
            for ref in refs
            if (purpose, ref) not in existing
        ]
        if known and not roots:
            return known
        if not roots:
            with read_connection(self.repo) as tx:
                current = latest(tx, self.project, run_id)
                if current:
                    self.sets[run_id] = current
                    self.remember_input_roots(run_id)
                    return self.sets[run_id]
                run = one(
                    tx,
                    "SELECT manifest_id FROM evaluation_writing_runs WHERE project_id=:p AND run_id=:r",
                    p=self.project,
                    r=run_id,
                )
                roots = [
                    dict(
                        purpose="evaluation",
                        ref=RuntimeRef(
                            record_kind="context_assembly", record_id=run["manifest_id"]
                        ).model_dump(mode="json"),
                    )
                ]

        def resolve_private(tx, requested, candidates):
            rows = metadata_access.read_entries(
                self.repo,
                tx,
                self.project,
                "e.run_id,e.input_set_id,c.record_id,c.record_kind",
                "c.record_id = ANY(CAST(:ids AS uuid[]))",
                records=True,
                ids=candidates,
            )
            owners = {row["run_id"] for row in rows}
            if owners - {run_id} and not owners <= set(lineage(tx, self.project, run_id)):
                from podgen.domain.errors import AccessDenied

                raise AccessDenied()
            private = {(str(row["record_id"]), row["record_kind"]) for row in rows}
            # A private evaluation alias cannot discharge a generation requirement.
            return [
                root
                for root in requested
                if root["purpose"] == "generation"
                or (root["ref"].get("record_id"), root["ref"].get("record_kind")) not in private
            ]

        self.sets[run_id] = bind(self.repo, self.project, run_id, roots, resolve_private=resolve_private)
        self.remember_input_roots(run_id)
        return self.sets[run_id]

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
            return authorize(self.repo, tx, self.project, self.sets[run_id]["set_id"])

    def publish(self, operation):
        return archive_write(self.repo, self.project, operation)

    def remember_physical(self, run_id, root_id, row, snapshot):
        from .physical_turn import descriptor

        self._physical = run_id, root_id, row["turn_index"], descriptor(row), snapshot

    def current_physical(self, run_id, root_id, index):
        if self._physical and self._physical[:3] == (run_id, root_id, index):
            return self._physical[3:]
        return None

    def remember_input_roots(self, run_id):
        self._inputs[run_id] = {
            (root.purpose, root.ref) for root in map(InputRoot.model_validate, self.sets[run_id]["roots"])
        }
