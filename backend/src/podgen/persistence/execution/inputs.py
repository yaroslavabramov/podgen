"""Append the new source references of a writing run in its publication transaction."""

from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef, BlobRef, Contract, RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import json_text, one, query

from ..project_access import LOCK_MEMBER
from .bindings import bind_references
from .live import authorize

MANIFEST = """
i.project_id,i.run_id,i.set_id,i.generation,i.identity,
(SELECT json_agg(r.roots ORDER BY r.generation) FROM execution_input_sets r
 WHERE r.project_id=i.project_id AND r.run_id=i.run_id AND r.generation<=i.generation) AS pages
"""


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


def latest(tx, project, run_id):
    row = one(
        tx,
        f"""SELECT {MANIFEST} FROM execution_input_sets i
        WHERE i.project_id=:p AND i.run_id=:r ORDER BY i.generation DESC LIMIT 1""",
        p=project,
        r=run_id,
    )
    return _restore(row) if row else None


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
            SELECT member.role,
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
        private = previous.pop("private")
        previous, known = _unpack(previous) if previous["set_id"] else (None, {})
        return member, (previous, known, private)

    def write(tx, acquired):
        previous, known, private = acquired
        repo.authorize_project(tx, project, write=True)
        # Purpose is part of the root identity. Promotion to generation must
        # perform its own walk even for an existing evaluation reference.
        requested = _indexed(resolve_private(tx, roots, candidates) if private else roots)
        combined = _ordered(known | requested)
        identity = digest(combined)
        if previous:
            authorize(repo, tx, project, previous["set_id"])
            if previous["identity"] == identity:
                return previous
        row = dict(
            project_id=project,
            run_id=run_id,
            set_id=uuid4(),
            generation=previous["generation"] + 1 if previous else 0,
            identity=identity,
            roots=combined,
        )
        additions = [requested[key] for key in sorted(requested.keys() - known.keys())]
        query(
            tx,
            """
            INSERT INTO execution_input_sets(project_id,run_id,set_id,generation,identity,roots)
            VALUES(:project_id,:run_id,:set_id,:generation,:identity,CAST(:roots AS json))
            """,
            **dict(row, roots=json_text(additions)),
        )
        bind_references(repo, tx, row, [InputRoot.model_validate(r) for r in additions])
        return row

    return archive_write(repo, project, write, acquire=acquire)
