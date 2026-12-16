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
from podgen.persistence.batch_insert import insert_rows
from podgen.persistence.database import json_text, one, query

from .live import INPUT_BATCH, StaleInputs, authorize
from .live_query import STALE_ROOTS_SQL
from .resources import GenerationBatch, compile_resources


class InputRoot(Contract):
    purpose: Literal["evaluation", "generation"]
    ref: ArtifactRef | RuntimeRef | BlobRef


def normalize(roots):
    try:
        values = [InputRoot.model_validate(root).model_dump(mode="json") for root in roots]
    except ValidationError as error:
        raise ContractError("invalid_execution_input_root") from error
    if not values:
        raise ContractError("empty_execution_input_roots")
    found = {digest(root): root for root in values}
    return [found[key] for key in sorted(found)]


def get(tx, project, set_id):
    row = one(tx, "SELECT * FROM execution_input_sets WHERE project_id=:p AND set_id=:s", p=project, s=set_id)
    if row is None:
        raise AccessDenied()
    return dict(row)


def replace_expansion(repo, tx, row, *, batch=None):
    resources, versions = compile_resources(repo, tx, row["project_id"], normalize(row["roots"]), batch=batch)
    query(
        tx,
        "DELETE FROM execution_input_resources WHERE project_id=:p AND set_id=:s",
        p=row["project_id"],
        s=row["set_id"],
    )
    for offset in range(0, len(resources), 128):
        insert_rows(
            tx,
            "execution_input_resources",
            [
                dict(
                    resource,
                    project_id=row["project_id"],
                    run_id=row["run_id"],
                    set_id=row["set_id"],
                    binding=json_text(resource["binding"]),
                )
                for resource in resources[offset : offset + 128]
            ],
            json_columns=("binding",),
        )
    query(
        tx,
        """INSERT INTO execution_input_expansions VALUES(:p,:r,:s,CAST(:versions AS jsonb),:hash)
          ON CONFLICT(project_id,run_id,set_id) DO UPDATE
          SET owner_versions=EXCLUDED.owner_versions,resource_hash=EXCLUDED.resource_hash""",
        p=row["project_id"],
        r=row["run_id"],
        s=row["set_id"],
        versions=json_text(versions),
        hash=digest(
            [{**resource, "owner_project_id": str(resource["owner_project_id"])} for resource in resources]
        ),
    )


def bind(repo, project, run_id, roots):
    """Only input/admission owners call this; publication never adds unknown refs."""

    def write(tx):
        repo.authorize_project(tx, project, write=True)
        run = one(
            tx,
            "SELECT actor_id FROM evaluation_writing_runs WHERE project_id=:p AND run_id=:r",
            p=project,
            r=run_id,
        )
        if run is None or run["actor_id"] != repo.actor_id or repo.purpose != "evaluation":
            raise AccessDenied()
        previous = one(
            tx,
            """SELECT * FROM execution_input_sets WHERE project_id=:p AND run_id=:r
                    ORDER BY generation DESC LIMIT 1""",
            p=project,
            r=run_id,
        )
        combined = normalize([*(previous["roots"] if previous else []), *roots])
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
        insert_rows(
            tx, "execution_input_sets", [dict(row, roots=json_text(combined))], json_columns=("roots",)
        )
        replace_expansion(repo, tx, row)
        authorize(repo, tx, project, row["set_id"], action=True)
        return row

    return publish_with_refresh(repo, project, write)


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
                replace_expansion(repo, tx, row, batch=batch)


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
