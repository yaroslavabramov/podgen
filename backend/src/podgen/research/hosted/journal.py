"""Project-visible immutable research records in the production repository."""

import io
from contextlib import contextmanager
from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import json_text, one, query
from podgen.persistence.runtime_publication import append_runtime_batch
from podgen.persistence.runtime_records import append_runtime
from podgen.persistence.session_locks import session_locks


def record_id(run_id, key):
    return uuid5(run_id, "hosted-research:" + key)


class ResearchJournal:
    def __init__(self, repo, project, run_id):
        self.repo, self.project, self.run_id = repo, project, run_id

    def read_operation(self):
        from podgen.persistence.read_authorization import read_operation

        return read_operation(self.repo)

    def for_generation(self):
        """Use only shareable inputs even when an evaluator owns the technical archive."""
        if self.repo.purpose == "generation":
            return self
        return ResearchJournal(self.repo.for_purpose("generation"), self.project, self.run_id)

    def authorize(self, *keys):
        """Check complete runtime dependencies without loading reports or HTTP bodies."""
        self.repo.authorize_runtime_many(self.project, [self.ref(key) for key in keys])

    def ref(self, key):
        return RuntimeRef(record_kind="tool_execution", record_id=record_id(self.run_id, key))

    def get(self, key):
        return self.get_many([key]).get(key)

    def get_many(self, keys):
        """Read existing checkpoints together, authorizing every returned body."""
        refs = {self.ref(key): key for key in keys}
        values = self.repo.get_existing_runtimes(self.project, refs)
        return {refs[ref]: body for ref, body in values.items()}

    def put(self, key, value):
        return self.repo.append_runtime(self.project, self.ref(key), value, replay=True)

    def _append(self, tx, records):
        # A standalone intent needs append_runtime's fresh-insert dispatch hook.
        if len(records) == 1:
            ref, value = records[0]
            return append_runtime(self.repo, tx, self.project, ref, value, replay=True)
        append_runtime_batch(
            self.repo, tx, self.project, [(ref, data, True) for ref, data in records], audience="project"
        )
        return records[0][0]

    def _attached(self, body, media, write):
        from podgen.persistence.blob_publication import publish_staged

        with self.repo.objects.stage(self.project, io.BytesIO(body), media) as staged:
            return publish_staged(self.repo, self.project, [staged], publish=write, public_only=True)

    def create_manifest(self, value, *, handoff=None):
        from podgen.domain.canonical import canonical_bytes

        from .projection import empty

        def write(tx, refs):
            manifest = dict(value, request_blob=refs[0].model_dump(mode="json"))
            records = [(self.ref("manifest"), manifest)]
            if handoff is not None:
                records.append(handoff)
            self._append(tx, records)
            self._insert_head(tx, empty())
            return manifest

        return self._attached(canonical_bytes(value["request"]), "application/json", write)

    def publish_report(self, text, result):
        def write(tx, refs):
            value = dict(result, report_text_blob=refs[0].model_dump(mode="json"))
            return self._append(tx, [(self.ref("result"), value)])

        return self._attached(text.encode(), "text/markdown", write)

    def _insert_head(self, tx, value):
        query(
            tx,
            """INSERT INTO hosted_research_heads(project_id,run_id,manifest_record_id,revision,projection)
            VALUES(:p,:r,:manifest,:revision,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING""",
            p=self.project,
            r=self.run_id,
            manifest=self.ref("manifest").record_id,
            revision=value["revision"],
            body=json_text(value),
        )

    def blob(self, body, media="application/json"):
        from podgen.persistence.blob_batch import save_blobs

        return save_blobs(self.repo, self.project, [(body, media)])[0].model_dump(mode="json")

    def bytes(self, key, blob):
        return self.repo.read_runtime_blob(self.project, self.ref(key), BlobRef.model_validate(blob))

    def head(self):
        from podgen.persistence.read_authorization import read_connection, read_operation

        from .projection import CONTRACT

        with read_operation(self.repo):
            with read_connection(self.repo) as tx:
                self.repo.authorize_project(tx, self.project)
                row = one(
                    tx,
                    "SELECT manifest_record_id,projection FROM hosted_research_heads WHERE project_id=:p AND run_id=:r",
                    p=self.project,
                    r=self.run_id,
                )
            if row and (
                row["manifest_record_id"] != self.ref("manifest").record_id
                or row["projection"].get("contract") != CONTRACT
            ):
                raise Conflict("hosted_research_head_binding_changed")
            if row is None:
                return None
            value = row["projection"]
            keys = {"manifest"}
            if value["current"]:
                keys.add(value["current"]["key"] + ":receipt")
            if value["last_exchange"]:
                last = value["last_exchange"]
                keys.add(last["key"] + (":receipt" if last["receipt"] else ":intent"))
            # Fresh, bounded closures, without fetching any previous HTTP body.
            self.authorize(*sorted(keys))
            return value

    def adopt_head(self, value):
        def write(tx):
            # Rebuilding a derived projection does not authorize new research.
            # Readers retain status/export access to older project-visible runs.
            self.repo.authorize_project(tx, self.project)
            self._insert_head(tx, value)

        # End the legacy replay snapshot before publishing, even on direct resume.
        archive_write(self.repo, self.project, write)
        return self.head()

    def exchange(self, key, value, previous=None, updated=None, body=None, agent_fee=None):
        """Commit the envelope, bytes binding, agent fee and poll cursor as a single unit."""
        from .receipt import BLOB_RECEIPT, EMPTY_RECEIPT

        if value.get("contract") in (BLOB_RECEIPT, EMPTY_RECEIPT):
            if (
                bool(body) != (value["contract"] == BLOB_RECEIPT)
                or value.get("raw_response_blob") is not None
            ):
                raise ContractError("hosted_research_invalid_receipt_body")
        elif body is not None:
            raise ContractError("hosted_research_unexpected_body")
        if (previous is None) != (updated is None):
            raise ValueError("Incomplete research head transition")

        def write(tx, refs=()):
            payload = dict(value, raw_response_blob=refs[0].model_dump(mode="json")) if refs else value
            records = [(self.ref(key), payload)]
            if agent_fee is not None:
                records.append((self.ref("agent-fee"), agent_fee))
            if updated is not None and updated["job_recorded"] and not previous["job_recorded"]:
                records.append(self._job(updated))
            ref = self._append(tx, records)
            if updated is not None:
                self._update_head(tx, previous, updated)
            return ref

        if not body:
            return archive_write(self.repo, self.project, write)
        # The response has already arrived. Upload once outside the SQL retry loop.
        return self._attached(body, "application/json", write)

    def _job(self, value):
        return self.ref("job"), dict(
            provider_job_id=value["current"]["id"],
            manifest_ref=self.ref("manifest").model_dump(mode="json"),
        )

    def _update_head(self, tx, previous, updated):
        row = one(
            tx,
            """UPDATE hosted_research_heads SET revision=:next,projection=CAST(:body AS jsonb)
                WHERE project_id=:p AND run_id=:r AND revision=:previous RETURNING revision""",
            p=self.project,
            r=self.run_id,
            previous=previous["revision"],
            next=updated["revision"],
            body=json_text(updated),
        )
        if row is None:
            raise Conflict("hosted_research_head_changed")

    def ensure_job(self, previous):
        if not previous["current"] or previous["job_recorded"] or previous.get("integrity_error"):
            return previous
        updated = deepcopy(previous)
        updated.update(revision=previous["revision"] + 1, job_recorded=True)

        def write(tx):
            self._append(tx, [self._job(updated)])
            self._update_head(tx, previous, updated)
            return updated

        return archive_write(self.repo, self.project, write)

    @property
    def lock_key(self):
        return f"hosted-research:{self.project}:{self.run_id}"

    @contextmanager
    def lock(self, *, write=True):
        with session_locks(
            self.repo.database,
            [self.lock_key],
            busy=Conflict("hosted_research_run_busy"),
            authorize=lambda tx: self.repo.authorize_project(tx, self.project, write=write),
        ):
            yield
