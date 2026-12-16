"""Persist an exact, independently revocable resource list for each input set."""

import hashlib
from dataclasses import dataclass
from itertools import batched
from uuid import UUID

from podgen.domain.canonical import canonical_bytes, digest
from podgen.persistence.database import json_text, query

from .live import decision
from .resources import resource_key

# Only metadata crosses this boundary. Keep a single fixed SQL shape for pages
# of any size and never place complete runtime or artifact bodies in the batch.
PAGE_SIZE = 1024


@dataclass(frozen=True)
class PreviousExpansion:
    set_id: UUID
    rows: dict
    encoded: dict


def _encode(row):
    return canonical_bytes({**row, "owner_project_id": str(row["owner_project_id"])})


def _resource_hash(encoded):
    # Preserve the canonical JSON array digest while encoding shared rows only
    # once for the predecessor check, the new digest and the insert batches.
    checksum = hashlib.sha256(b"[")
    for index, item in enumerate(encoded):
        if index:
            checksum.update(b",")
        checksum.update(item)
    checksum.update(b"]")
    return checksum.hexdigest()


def previous_resources(repo, tx, previous):
    """Reuse only the exact preceding expansion in the current write snapshot."""
    if previous is None or digest(previous["roots"]) != previous["identity"]:
        return None
    project, set_id = previous["project_id"], previous["set_id"]
    sql, params = decision(repo, project, [(set_id, True)])
    # Semantic provenance can attach to an existing runtime after admission.
    # The latest cumulative evaluation set already covers all earlier sets of
    # this run. Other runs and purposes require the complete provenance walk.
    values = query(
        tx,
        f"""SELECT x.resource_hash,r.purpose,r.resource_kind,r.owner_project_id,r.identity,
                   r.binding,r.read_required,r.privacy_required,
                   CASE WHEN r.resource_kind='runtime' THEN EXISTS(
                       SELECT 1 FROM semantic_execution_links l
                       JOIN execution_entries e USING(project_id,entry_id)
                       WHERE l.project_id=r.owner_project_id AND l.runtime_record_id=r.identity::uuid
                         AND (e.project_id<>:p OR e.run_id<>:r OR r.purpose<>'evaluation')
                       OFFSET 0
                   ) ELSE false END AS external_source
            FROM ({sql}) d
            JOIN execution_input_expansions x ON x.project_id=:p AND x.run_id=:r AND x.set_id=:s
            JOIN execution_input_resources r USING(project_id,run_id,set_id)
            WHERE d.allowed AND cardinality(d.stale_sets)=0""",
        **params,
        r=previous["run_id"],
        s=set_id,
    ).mappings()
    rows, expected = {}, None
    for value in values:
        row = dict(value)
        if row.pop("external_source"):
            return None
        expected = row.pop("resource_hash")
        rows[resource_key(row)] = row
    # A missing or damaged disposable projection requires the full root walk.
    encoded = {key: _encode(rows[key]) for key in sorted(rows)}
    if not rows or _resource_hash(encoded.values()) != expected:
        return None
    return PreviousExpansion(set_id, rows, encoded)


_INSERT = """
INSERT INTO execution_input_resources
 (project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity,
  binding,read_required,privacy_required)
"""

_PAGE = (
    _INSERT
    + """
SELECT :p,:r,:s,item.* FROM jsonb_to_recordset(CAST(:items AS jsonb))
 AS item(purpose text,resource_kind text,owner_project_id uuid,identity text,
         binding jsonb,read_required boolean,privacy_required boolean)
"""
)

# Materialize the small patch before the copy starts. A nested anti-join
# against the growing destination otherwise keeps rescanning its own inserts.
_COPY = (
    """
WITH changed AS MATERIALIZED (
 SELECT purpose,resource_kind,owner_project_id,identity
 FROM execution_input_resources WHERE project_id=:p AND run_id=:r AND set_id=:s
)
"""
    + _INSERT
    + """
SELECT :p,:r,:s,purpose,resource_kind,owner_project_id,identity,binding,read_required,privacy_required
FROM execution_input_resources old
WHERE project_id=:p AND run_id=:r AND set_id=:previous AND NOT EXISTS (
 SELECT 1 FROM changed added
 WHERE added.purpose=old.purpose
   AND added.resource_kind=old.resource_kind AND added.owner_project_id=old.owner_project_id
   AND added.identity=old.identity)
"""
)

_STAMP = """
INSERT INTO execution_input_expansions VALUES(:p,:r,:s,CAST(:versions AS jsonb),:hash)
ON CONFLICT(project_id,run_id,set_id) DO UPDATE
 SET owner_versions=EXCLUDED.owner_versions,resource_hash=EXCLUDED.resource_hash
"""


def store(tx, row, resources, versions, *, previous=None):
    keys = dict(p=row["project_id"], r=row["run_id"], s=row["set_id"])
    # Send just new conditions and any read/privacy promotions. Copy the rest
    # locally so every historical generation keeps its own withdrawal edges.
    changed, encoded = [], []
    for item in resources:
        key = resource_key(item)
        if previous and previous.rows.get(key) == item:
            encoded.append(previous.encoded[key])
        else:
            changed.append(_encode(item))
            encoded.append(changed[-1])
    for page in batched(changed, PAGE_SIZE):
        query(tx, _PAGE, **keys, items="[" + b",".join(page).decode() + "]")
    sql = _STAMP
    if previous:
        sql = f"WITH inherited AS ({_COPY}) " + sql
        keys.update(previous=previous.set_id)
    query(tx, sql, **keys, versions=json_text(versions), hash=_resource_hash(encoded))
