"""Direct bounded journal reads; technical control does not load its parent graph."""

from itertools import batched
from uuid import UUID

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied
from podgen.domain.references import walk_values

from .acquisition_policy import VERSION
from .artifact_frontier import SQL as ARTIFACT_FRONTIER
from .blob_access import BLOB_COLUMNS, validate_identity
from .database import bounded_rows, query
from .read_authorization import read_connection, read_operation


def load(repo, project, references):
    """Legacy records retain full reads. New receipts check only their own data."""
    if not references:
        return {}
    with read_operation(repo):
        with read_connection(repo) as tx:
            repo.authorize_project(tx, project)
            rows = list(
                query(
                    tx,
                    """SELECT r.*,
                EXISTS(SELECT 1 FROM runtime_blob_refs b JOIN blob_access_revocations v
                    USING(project_id,sha256) WHERE b.project_id=r.project_id AND b.record_id=r.record_id)
                OR EXISTS(SELECT 1 FROM execution_record_withdrawals w
                    WHERE w.project_id=r.project_id AND w.record_id=r.record_id) AS denied,
                EXISTS(SELECT 1 FROM runtime_blob_refs b JOIN protected_byte_hashes h
                    USING(project_id,sha256) WHERE b.project_id=r.project_id AND b.record_id=r.record_id) AS protected
                FROM runtime_records r WHERE project_id=:p AND record_id=ANY(:ids)""",
                    p=project,
                    ids=[ref.record_id for ref in references],
                ).mappings()
            )
            result, legacy, outputs = {}, [], []
            for row in rows:
                if row["reference_policy"] != VERSION:
                    legacy.append(next(ref for ref in references if ref.record_id == row["record_id"]))
                    continue
                validate_identity(
                    evaluator_only=row["protected"],
                    access_revoked=row["denied"],
                    purpose=repo.purpose,
                    role=repo.authorize_project(tx, project),
                )
                if row["audience"] != "project" or row["record_kind"] != "acquisition_record":
                    raise AccessDenied()
                result[row["record_id"]] = row["payload"]
                if row["journal_binding"]["stage"] in ("outcome", "result"):
                    outputs.extend(
                        ref for _, _, ref in walk_values(row["payload"]) if isinstance(ref, ArtifactRef)
                    )
            if outputs:
                from .runtime_records import validate_runtime_inputs

                validate_runtime_inputs(repo, tx, project, outputs, "project")
        for batch in batched(legacy, 64):
            result.update(
                zip((ref.record_id for ref in batch), repo.get_runtime_many(project, batch), strict=True)
            )
        return JournalRead(result, rows)


class JournalRead(dict):
    def __init__(self, payloads, rows):
        super().__init__(payloads)
        self.rows = rows


# A batch of documents often shares one policy. Return its graph once per
# bounded read. Other inputs still go through normal authorization on demand.
_POLICY_IDS = """ARRAY(
    SELECT DISTINCT a.revision_id FROM journal j
    JOIN runtime_artifact_refs a USING (project_id,record_id)
    WHERE j.reference_policy=:policy AND j.journal_binding->>'stage'='request'
        AND a.kind='Policy' LIMIT 64
)"""
_PUBLICATION_INPUTS = f"""
    WITH journal AS (SELECT * FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids))
    SELECT j.*,
        CASE WHEN row_number() OVER ()=1
            THEN (SELECT jsonb_agg(f) FROM ({ARTIFACT_FRONTIER.format(ids=_POLICY_IDS)}) f)
        END AS policies,
        CASE WHEN j.reference_policy=:policy AND j.journal_binding->>'stage' IN ('original','extracted')
            THEN (SELECT to_jsonb(f) FROM (
                SELECT {BLOB_COLUMNS} FROM runtime_blob_refs a
                JOIN blobs b USING (project_id,storage_key)
                WHERE a.project_id=j.project_id AND a.record_id=j.record_id
            ) f)
        END AS binding
    FROM journal j
"""


def publication_inputs(repo, tx, project, ids):
    """Seed the publisher's live snapshot from the validated journal links."""
    from .access_facts import access_facts

    facts = access_facts(repo, tx)
    records = {}
    for row in bounded_rows(tx, _PUBLICATION_INPUTS, ids, p=project, policy=VERSION):
        records[row["record_id"]] = row
        if policies := row["policies"]:
            for policy in policies:
                for key in ("project_id", "artifact_id", "revision_id"):
                    policy[key] = UUID(policy[key])
            facts.artifacts.accept_frontier(policies)
        if blob := row["binding"]:
            blob["project_id"] = project
            facts.blobs.rows[project, blob["storage_key"]] = blob
    return records
