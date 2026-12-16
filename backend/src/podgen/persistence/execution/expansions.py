"""Project each set as an exact prefix of one immutable resource series."""

import hashlib
from dataclasses import dataclass
from itertools import batched
from uuid import UUID, uuid4

from podgen.domain.canonical import canonical_bytes, digest
from podgen.persistence.database import json_text, query

from .entry_denials import LINKED_ENTRY
from .live import decision, verify_decision
from .resources import resource_key

# Only metadata crosses this boundary. Keep a single fixed SQL shape for pages
# of any size and never place complete runtime or artifact bodies in the batch.
PAGE_SIZE = 1024


@dataclass(frozen=True)
class PreviousExpansion:
    set_id: UUID
    series_id: UUID
    ordinal: int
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
        f"""SELECT CASE WHEN row_number() OVER ()=1 THEN
                     jsonb_build_object('hash',x.resource_hash,'series',p.series_id,'ordinal',p.ordinal,
                                        'allowed',d.allowed,'stale_sets',d.stale_sets)
                   END AS header,
                   r.purpose,r.resource_kind,r.owner_project_id,r.identity,
                   r.binding,r.read_required,r.privacy_required,
                   CASE WHEN r.resource_kind='runtime' THEN EXISTS(
                       SELECT 1 {LINKED_ENTRY}
                       WHERE l.project_id=r.owner_project_id AND l.runtime_record_id=r.identity::uuid
                         AND (e.project_id<>:p OR e.run_id<>:r OR r.purpose<>'evaluation')
                       OFFSET 0
                   ) ELSE false END AS external_source
            FROM ({sql}) d
            JOIN execution_input_expansions x ON x.project_id=:p AND x.run_id=:r AND x.set_id=:s
            JOIN execution_input_points p USING(project_id,run_id,set_id)
            JOIN execution_series_resources r USING(project_id,run_id,series_id)
            WHERE p.active AND r.ordinal<=p.ordinal AND d.allowed AND cardinality(d.stale_sets)=0""",
        **params,
        r=previous["run_id"],
        s=set_id,
    ).mappings()
    rows, header = {}, None
    for value in values:
        row = dict(value)
        if row.pop("external_source"):
            return None
        header = row.pop("header") or header
        rows[resource_key(row)] = row
    # A missing or damaged disposable projection requires the full root walk.
    encoded = {key: _encode(rows[key]) for key in sorted(rows)}
    if header is None or _resource_hash(encoded.values()) != header["hash"]:
        return None
    verify_decision(repo, tx, project, [(set_id, True)], header)
    return PreviousExpansion(set_id, UUID(header["series"]), header["ordinal"], rows, encoded)


_CREATE = """
created AS (
 INSERT INTO execution_input_sets(project_id,run_id,set_id,generation,identity,roots)
 VALUES(:p,:r,:s,:generation,:identity,CAST(:roots AS json))
),
"""

_STAMP = """
WITH {creation} point AS (
 INSERT INTO execution_input_points(project_id,run_id,set_id,series_id,ordinal)
 VALUES(:p,:r,:s,:series,:ordinal)
), resources AS ({page})
INSERT INTO execution_input_expansions VALUES(:p,:r,:s,CAST(:versions AS jsonb),:hash)
ON CONFLICT(project_id,run_id,set_id) DO UPDATE
 SET owner_versions=EXCLUDED.owner_versions,resource_hash=EXCLUDED.resource_hash
"""

_PAGE = """
INSERT INTO execution_series_resources
 (project_id,run_id,series_id,ordinal,purpose,resource_kind,owner_project_id,identity,
  binding,read_required,privacy_required)
SELECT :p,:r,:series,:ordinal,item.* FROM jsonb_to_recordset(CAST(:items AS jsonb))
 AS item(purpose text,resource_kind text,owner_project_id uuid,identity text,
         binding jsonb,read_required boolean,privacy_required boolean)
"""


def store(tx, row, resources, versions, *, previous=None, create=False):
    # Only an exact superset can continue the series. A promotion (including
    # privacy-only to read-required), removal or binding change starts afresh.
    rows = {resource_key(item): item for item in resources}
    if previous and any(rows.get(key) != item for key, item in previous.rows.items()):
        previous = None
    series = previous.series_id if previous else uuid4()
    ordinal = previous.ordinal + 1 if previous else 0
    changed, encoded = [], {}
    for key, item in rows.items():
        if previous and key in previous.rows:
            encoded[key] = previous.encoded[key]
        else:
            encoded[key] = _encode(item)
            changed.append(encoded[key])
    keys = dict(p=row["project_id"], r=row["run_id"], series=series, ordinal=ordinal)
    # Publish the immutable roots, first resource page and projection together.
    # Rebuilding an existing set never requires permission to insert new roots.
    pages = batched(changed, PAGE_SIZE)
    first = next(pages, ())
    creation = (
        dict(generation=row["generation"], identity=row["identity"], roots=json_text(row["roots"]))
        if create
        else {}
    )
    query(
        tx,
        _STAMP.format(creation=_CREATE if create else "", page=_PAGE),
        **keys,
        **creation,
        s=row["set_id"],
        items="[" + b",".join(first).decode() + "]",
        versions=json_text(versions),
        hash=_resource_hash(encoded.values()),
    )
    for page in pages:
        query(tx, _PAGE, **keys, items="[" + b",".join(page).decode() + "]")
    return PreviousExpansion(row["set_id"], series, ordinal, rows, encoded)
