"""One run's prepared inputs and request references; no permission cache."""

import json

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.references import walk_values
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.private_journal import state
from podgen.persistence.private_journal.inputs import bind, latest
from podgen.persistence.read_authorization import read_connection
from podgen.runtime.editorial.contracts import run_manifest_ref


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
