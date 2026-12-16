"""One run's prepared inputs and expected coordinator revision; no permission cache."""

import json
from collections import defaultdict

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.references import walk_values
from podgen.persistence.database import one, query
from podgen.persistence.execution.inputs import bind, publish_with_refresh
from podgen.persistence.private_journal import access, state
from podgen.persistence.private_journal.lineage import lineage
from podgen.persistence.read_authorization import read_connection
from podgen.runtime.evaluation.contracts import run_manifest_ref


class ExecutionSession:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project
        self.sets = {}
        self._physical = None
        self._issued = None
        self._receipt = None
        self._continuation = None
        self._bindings = {}
        self._generic_inputs = {}
        self._head_run, self._head = None, None
        self._charge_run, self._charge_step, self._charges = None, None, {}

    def prepare(self, run_id, *, evaluation=(), generation=()):
        known = self.sets.get(run_id)
        existing = {digest(root) for root in known["roots"]} if known else set()
        roots, technical = [], []
        for purpose, refs in (("evaluation", evaluation), ("generation", generation)):
            for ref in refs:
                root = dict(purpose=purpose, ref=ref.model_dump(mode="json"))
                if digest(root) in existing:
                    continue
                roots.append(root)
                if purpose == "evaluation" and isinstance(ref, RuntimeRef):
                    technical.append(ref.record_id)
        if technical:
            with read_connection(self.repo) as tx:
                rows = list(
                    query(
                        tx,
                        """SELECT run_id,input_set_id,archive_ids FROM execution_entries
                    WHERE project_id=:p AND archive_ids && CAST(:ids AS uuid[])""",
                        p=self.project,
                        ids=technical,
                    ).mappings()
                )
                private = {str(identity) for row in rows for identity in row["archive_ids"]}
                # One continuation can retain many entries from the same
                # input set. Resolve its ancestry once and authorize by owner.
                owners = defaultdict(set)
                for row in rows:
                    owners[row["run_id"]].add(row["input_set_id"])
                if owners.keys() - {run_id} and not owners.keys() <= set(lineage(tx, self.project, run_id)):
                    from podgen.domain.errors import AccessDenied

                    raise AccessDenied()
                for owner, inputs in owners.items():
                    access.input_sets(self.repo, tx, self.project, owner, [(key, False) for key in inputs])
            roots = [root for root in roots if root["ref"].get("record_id") not in private]
        if known and not roots:
            return known
        if not roots:
            with read_connection(self.repo) as tx:
                latest = one(
                    tx,
                    "SELECT * FROM execution_input_sets WHERE project_id=:p AND run_id=:r ORDER BY generation DESC LIMIT 1",
                    p=self.project,
                    r=run_id,
                )
                if latest:
                    self.sets[run_id] = dict(latest)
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
        self.sets[run_id] = bind(self.repo, self.project, run_id, roots)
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

    def committed(self, run_id, head):
        # A replay acknowledges an old entry, never a new projection. Force
        # the next read to observe the current database head in that case.
        self._head_run, self._head = (run_id if head is not None else None), head
        self._issued = None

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
        the request owner, withdrawals and the expected head before sending.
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
        self._charges.clear()
        self._bindings.clear()

    def authorize_inputs(self, run_id, *, action=False):
        from podgen.persistence.execution.reads import authorize_inputs

        return authorize_inputs(self.repo, self, run_id, action=action)

    def publish(self, operation):
        # Compatibility for input-only authorization boundaries. LLM facts use
        # typed Checkpoint exclusively; there is no append/callback write API.
        return publish_with_refresh(self.repo, self.project, operation)

    def charge_scope(self, run_id, step_id):
        if (self._charge_run, self._charge_step) != (run_id, step_id):
            previous = self.current_head(run_id)
            self._fresh_charge_step = previous is None or previous["active_step_id"] != step_id
            self._charge_run, self._charge_step, self._charges = run_id, step_id, {}

    def charge(self, operation):
        if operation not in self._charges:
            from .checkpoint_accounting import load

            if len(self._charges) >= 4:
                self._charges.clear()
            self._charges[operation] = (0, {}) if self._fresh_charge_step else load(self, operation)
        return self._charges[operation]

    def charges_committed(self, command):
        self.charge_scope(command.run_id, command.step_id)
        for change in command.charges:
            if len(self._charges) >= 4 and change.operation_id not in self._charges:
                self._charges.clear()
            self._charges[change.operation_id] = change.expected_revision + 1, change.new

    def remember_physical(self, run_id, root_id, row, snapshot):
        from .physical_turn import descriptor

        self._physical = run_id, root_id, row["turn_index"], descriptor(row), snapshot

    def current_physical(self, run_id, root_id, index):
        if self._physical and self._physical[:3] == (run_id, root_id, index):
            return self._physical[3:]
        return None

    def reference_owner(self, reference):
        for alias, entry in self._bindings.values():
            if alias == reference:
                return entry
        return None

    def remember_checkpoint(self, command):
        if command.kind != "accounting_correction":
            self._continuation = command.run_id, command.attempt_id, command.entry_id
        for view in command.views:
            payload = view["payload"]
            kind = payload.get("event_kind")
            slot = {
                "count_intent": "count_intent",
                "source_context_count_intent": "count_intent",
                "count_response": "count_receipt",
                "source_context_count": "count_receipt",
                "provider_response": "provider_receipt",
            }.get(kind)
            if payload.get("contract") == "model-request-v1":
                slot = "root_request" if command.step_index is None else "physical_request"
            if slot == "provider_receipt":
                from uuid import UUID

                self._receipt = (
                    command.run_id,
                    command.attempt_id,
                    command.step_index,
                    dict(payload, _record_id=UUID(view["record_id"])),
                )
            if slot:
                self._bindings[slot] = (view["record_id"], command.entry_id)

    def remember_input_roots(self, run_id):
        self._generic_inputs[run_id] = {
            root["ref"]["record_id"] for root in self.sets[run_id]["roots"] if "record_id" in root["ref"]
        }

    def generic_input(self, run_id, record_id):
        return record_id in self._generic_inputs.get(run_id, ())

    def continuation(self, run_id, attempt_id):
        if self._continuation and self._continuation[:2] == (run_id, attempt_id):
            return self._continuation[2]
        with read_connection(self.repo) as tx:
            row = one(
                tx,
                """SELECT entry_id FROM execution_entries
                WHERE project_id=:p AND run_id=:r AND attempt_id=:attempt
                  AND checkpoint_kind <> 'accounting_correction'
                ORDER BY revision DESC LIMIT 1""",
                p=self.project,
                r=run_id,
                attempt=attempt_id,
            )
        return row["entry_id"] if row else None

    def provider_receipt(self, run_id, attempt_id, index):
        if self._receipt and self._receipt[:3] == (run_id, attempt_id, index):
            return self._receipt[3]
        return None
