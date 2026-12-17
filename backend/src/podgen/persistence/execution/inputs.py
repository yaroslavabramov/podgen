"""Trusted input binder. Flat metadata can be rebuilt from immutable roots."""

from functools import partial
from itertools import batched, groupby
from operator import itemgetter
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, BlobRef, Contract, RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one, query

from ..project_access import LOCK_MEMBER
from .expansions import previous_resources, store
from .live import INPUT_BATCH, StaleInputs, authorize
from .live_query import MANIFEST, STALE_ROOTS_SQL
from .resources import GenerationBatch, compile_resources


class InputRoot(Contract):
    purpose: Literal["evaluation", "generation"]
    ref: ArtifactRef | RuntimeRef | BlobRef


def _indexed(roots):
    try:
        values = [InputRoot.model_validate(root).model_dump(mode="json") for root in roots]
    except ValidationError as error:
        raise ContractError("invalid_execution_input_root") from error
    return {digest(root): root for root in values}


def _ordered(found):
    if not found:
        raise ContractError("empty_execution_input_roots")
    return [found[key] for key in sorted(found)]


def normalize(roots):
    return _ordered(_indexed(roots))


def _unpack(row):
    result = dict(row)
    pages = result.pop("pages")
    indexed = _indexed(root for page in pages for root in page)
    roots = _ordered(indexed)
    if len(pages) != result["generation"] + 1 or digest(roots) != result["identity"]:
        raise ContractError("execution_input_history_mismatch")
    return dict(result, roots=roots), indexed


def _restore(row):
    result, _ = _unpack(row)
    return result


def get(tx, project, set_id):
    row = one(
        tx,
        f"SELECT {MANIFEST} FROM execution_input_sets i WHERE i.project_id=:p AND i.set_id=:s",
        p=project,
        s=set_id,
    )
    if row is None:
        raise AccessDenied()
    return _restore(row)


def latest(tx, project, run_id):
    row = one(
        tx,
        f"""SELECT {MANIFEST} FROM execution_input_sets i
        WHERE i.project_id=:p AND i.run_id=:r ORDER BY i.generation DESC LIMIT 1""",
        p=project,
        r=run_id,
    )
    return _restore(row) if row else None


def replace_expansion(repo, tx, row, *, batch=None):
    resources, versions = compile_resources(repo, tx, row["project_id"], row["roots"], batch=batch)
    query(
        tx,
        "UPDATE execution_input_points SET active=false WHERE project_id=:p AND set_id=:s AND active",
        p=row["project_id"],
        s=row["set_id"],
    )
    # Repairs own a new series. They can share only with earlier repairs of
    # the same run from this very snapshot, never with an untouched successor.
    saved = store(tx, row, resources, versions, previous=batch.stored if batch else None)
    if batch:
        batch.stored = saved


def _extend(repo, tx, row, previous, additions, version):
    # One reader owns both the live predecessor decision and expansion of
    # newly referenced outputs. Never reuse this snapshot for another bind.
    with GenerationBatch(repo, tx, repair=False) as batch:
        batch.versions[row["project_id"]] = version
        # A generation addition must not inherit the predecessor's evaluation
        # grant. Only evaluation-only extensions can share that reader.
        reader = (
            repo if any(root["purpose"] == "generation" for root in additions) else batch.reader("all", ())
        )
        base = previous_resources(reader, tx, previous)
        roots = additions if base is not None else row["roots"]
        resources, versions = compile_resources(
            repo, tx, row["project_id"], roots, batch=batch, previous=base
        )
        store(tx, row, resources, versions, previous=base, additions=additions)


def bind(repo, project, run_id, roots, *, resolve_private=None):
    """Only input/admission owners call this; publication never adds unknown refs."""
    roots = tuple(roots)
    candidates = []
    if resolve_private is not None:
        candidates = [
            root["ref"]["record_id"]
            for root in roots
            if root["purpose"] == "evaluation" and "record_id" in root["ref"]
        ]
    aliases = (
        """EXISTS(SELECT 1 FROM execution_entries WHERE project_id=:p
                   AND archive_ids && CAST(:candidates AS uuid[]))"""
        if candidates
        else "false"
    )

    def acquire(tx):
        current = one(
            tx,
            f"""WITH {LOCK_MEMBER}
            SELECT member.role, (SELECT validity_version FROM projects WHERE project_id=:p) AS version,
                   {aliases} AS private, latest.* FROM member CROSS JOIN evaluation_writing_runs w
            LEFT JOIN LATERAL (
                SELECT {MANIFEST} FROM execution_input_sets i WHERE i.project_id=w.project_id AND i.run_id=w.run_id
                ORDER BY i.generation DESC LIMIT 1
            ) latest ON true WHERE w.project_id=:p AND w.run_id=:r AND w.actor_id=:actor""",
            p=project,
            r=run_id,
            actor=repo.actor_id,
            candidates=candidates,
        )
        if current is None or repo.purpose != "evaluation":
            raise AccessDenied()
        previous = dict(current)
        member = {"role": previous.pop("role")}
        version, private = previous.pop("version"), previous.pop("private")
        previous, known = _unpack(previous) if previous["set_id"] else (None, {})
        return member, (previous, known, version, private)

    def write(tx, acquired):
        previous, known, version, private = acquired
        repo.authorize_project(tx, project, write=True)
        # Purpose is part of the root identity. Promotion to generation must
        # perform its own walk even for an existing evaluation reference.
        requested = _indexed(resolve_private(tx, roots, candidates) if private else roots)
        combined = _ordered(known | requested)
        identity = digest(combined)
        if previous and previous["identity"] == identity:
            row = dict(previous)
            try:
                authorize(repo, tx, project, row["set_id"], action=True)
            except StaleInputs:
                replace_expansion(repo, tx, row)
                authorize(repo, tx, project, row["set_id"], action=True)
            return row
        row = dict(
            project_id=project,
            run_id=run_id,
            set_id=uuid4(),
            generation=previous["generation"] + 1 if previous else 0,
            identity=identity,
            roots=combined,
        )
        additions = [requested[key] for key in sorted(requested.keys() - known.keys())]
        _extend(repo, tx, row, previous, additions, version)
        authorize(repo, tx, project, row["set_id"], action=True)
        return row

    return publish_with_refresh(repo, project, write, acquire=acquire)


def publish_with_refresh(repo, project, write, *, acquire=None):
    """Rebuild stale ancestors before retrying the rolled-back metadata transaction."""
    retries = {}
    pending = [(project, write)]
    while pending:
        owner, operation = pending[-1]
        try:
            if operation is write and acquire is not None:
                result = archive_write(repo, owner, operation, acquire=acquire)
            else:
                result = archive_write(repo, owner, operation)
        except StaleInputs as stale:
            stale.check_retries(retries, limit=3)
            pending.extend(_refresh_jobs(repo, stale.project, stale.set_ids))
        else:
            pending.pop()
            if not pending:
                return result


def _refresh_page(repo, project, set_ids, tx):
    repo.authorize_project(tx, project)
    # Another writer may have repaired the list before we acquired the fence.
    rows = query(tx, STALE_ROOTS_SQL, p=project, sets=list(set_ids))
    for run_id, generations in groupby(rows.mappings(), key=itemgetter("run_id")):
        if run_id is None:
            raise AccessDenied()
        with GenerationBatch(repo, tx) as batch:
            for row in generations:
                replace_expansion(repo, tx, _restore(row), batch=batch)


def _refresh_jobs(repo, project, set_ids):
    for page in batched(set_ids, INPUT_BATCH):
        yield project, partial(_refresh_page, repo, project, page)


def refresh_stale(repo, project, set_ids):
    for owner, write in _refresh_jobs(repo, project, set_ids):
        publish_with_refresh(repo, owner, write)


def refresh(repo, project, set_id):
    """Force a complete rebuild from the immutable manifest."""

    def write(tx):
        repo.authorize_project(tx, project)
        row = get(tx, project, set_id)
        # Metadata is derived under current complete rules; no original payload,
        # root identity or input generation is modified.
        replace_expansion(repo, tx, row)

    return publish_with_refresh(repo, project, write)
