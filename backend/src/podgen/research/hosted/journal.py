"""Project-visible immutable research records in the production repository."""

import io
from contextlib import contextmanager
from copy import deepcopy
from uuid import uuid5

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import json_text, one, query
from podgen.persistence.runtime_records import append_runtime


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

    def create_manifest(self, value):
        from .projection import empty

        def write(tx):
            ref = append_runtime(self.repo, tx, self.project, self.ref("manifest"), value, replay=True)
            self._insert_head(tx, empty())
            return ref

        return archive_write(self.repo, self.project, write)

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
        return self.repo.save_blob(self.project, io.BytesIO(body), media).model_dump(mode="json")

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
        from podgen.persistence.blob_publication import publish_staged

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
            ref = append_runtime(self.repo, tx, self.project, self.ref(key), payload, replay=True)
            if agent_fee is not None:
                append_runtime(self.repo, tx, self.project, self.ref("agent-fee"), agent_fee, replay=True)
            if updated is not None:
                if updated["job_recorded"] and not previous["job_recorded"]:
                    self._append_job(tx, updated)
                self._update_head(tx, previous, updated)
            return ref

        if not body:
            return archive_write(self.repo, self.project, write)
        # The response has already arrived. Upload once outside the SQL retry loop.
        with self.repo.objects.stage(self.project, io.BytesIO(body), "application/json") as staged:
            return publish_staged(self.repo, self.project, [staged], publish=write)

    def _append_job(self, tx, value):
        append_runtime(
            self.repo,
            tx,
            self.project,
            self.ref("job"),
            dict(
                provider_job_id=value["current"]["id"],
                manifest_ref=self.ref("manifest").model_dump(mode="json"),
            ),
            replay=True,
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
            self._append_job(tx, updated)
            self._update_head(tx, previous, updated)
            return updated

        return archive_write(self.repo, self.project, write)

    @property
    def lock_key(self):
        return f"hosted-research:{self.project}:{self.run_id}"

    @contextmanager
    def lock(self, *, write=True):
        with self.repo.database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as tx:
            self.repo.authorize_project(tx, self.project, write=write)
            key = self.lock_key
            if not one(tx, "SELECT pg_try_advisory_lock(hashtextextended(:key,0)) AS held", key=key)["held"]:
                raise Conflict("hosted_research_run_busy")
            try:
                yield
            finally:
                query(tx, "SELECT pg_advisory_unlock(hashtextextended(:key,0))", key=key)
