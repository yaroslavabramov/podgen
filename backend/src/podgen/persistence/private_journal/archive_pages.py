"""Freeze selected attempts. Stream immutable events and snapshot the mutable turn descriptors."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid5

from podgen.persistence.database import query
from podgen.persistence.read_authorization import checked_node, read_connection

from . import access, metadata_access
from .archive import ExecutionArchiveAdapter
from .current_state import authorize_history, identity_row

BATCH = 64


@dataclass(frozen=True)
class Attempt:
    revision: int
    turns: Path | None
    owners: tuple[UUID, ...]


def authorize_attempts(repo, project, run_id, ids):
    """Include private state changes without archive aliases or blobs."""
    with read_connection(repo) as tx:
        access.run_access(repo, tx, project, run_id)
        checked_node(
            repo,
            tx,
            ("export_attempts", project, run_id, tuple(ids)),
            lambda: authorize_history(repo, tx, project, run_id, ids),
        )


def _limits(tx, project, run_id, ids, directory):
    return {
        row["id"]: Attempt(row["revision"], directory / str(row["id"]) if directory else None, ids)
        for row in query(
            tx,
            """SELECT a.id,
            COALESCE((SELECT max(revision) FROM execution_entries
              WHERE project_id=:p AND run_id=:r AND attempt_id=a.id),0) AS revision
            FROM unnest(CAST(:ids AS uuid[])) AS a(id)""",
            p=project,
            r=run_id,
            ids=list(ids),
        ).mappings()
    }


def _turn_rows(tx, project, run_id, ids):
    cursor, index = UUID(int=0), -1
    while True:
        rows = list(
            query(
                tx,
                """SELECT DISTINCT ON (attempt_id,step_index) attempt_id,step_index,descriptor
                FROM execution_step_states
                WHERE project_id=:p AND run_id=:r AND attempt_id=ANY(CAST(:ids AS uuid[]))
                  AND (attempt_id,step_index)>(:cursor,:index)
                ORDER BY attempt_id,step_index,revision DESC LIMIT :batch""",
                p=project,
                r=run_id,
                ids=list(ids),
                cursor=cursor,
                index=index,
                batch=BATCH,
            ).mappings()
        )
        for row in rows:
            cursor, index = row["attempt_id"], row["step_index"]
            yield cursor, row["descriptor"]
        if len(rows) < BATCH:
            return


def _snapshot(repo, project, run_id, ids, turns, directory):
    with read_connection(repo) as tx:
        authorize_attempts(repo, project, run_id, ids)
        result = _limits(tx, project, run_id, ids, directory)
        if turns:
            for attempt in turns:
                result[attempt].turns.unlink(missing_ok=True)
            for owner, row in _turn_rows(tx, project, run_id, turns):
                with result[owner].turns.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(row, default=str) + "\n")
        return result


@contextmanager
def snapshot(journal, run_id, roots, *, turns=()):
    """No transaction is lent to the caller. The snapshot contains no grants."""
    with TemporaryDirectory(prefix=".archive-turns-") as directory:
        result = {}
        turns = set(turns)
        for ids in batched((root["invocation_id"] for root in roots), BATCH):
            result.update(
                _snapshot(
                    journal.repo, journal.project, run_id, ids, turns.intersection(ids), Path(directory)
                )
            )
        yield result


def event_row(project, root, row):
    return dict(
        project_id=project,
        invocation_id=root["invocation_id"],
        event_id=uuid5(row["record_id"], "event/3"),
        record_id=row["record_id"],
        event_kind=row["event_kind"],
        source_turn_index=row["source_turn_index"],
        sequence=row["revision"] * 128 + row["position"],
    )


def event_batches(journal, root, limits, *, bodies=True):
    """Page by record within a stable upper bound, including multi-event steps."""
    cursor = (0, -1)
    repo, project = journal.repo, journal.project

    while True:
        with read_connection(repo) as tx:
            rows = metadata_access.attempt_entries(
                repo,
                tx,
                project,
                root["run_id"],
                root["invocation_id"],
                cursor,
                limits.revision,
                BATCH,
                include_payload=bodies,
            )
            if not rows:
                return
            authorize_attempts(repo, project, root["run_id"], limits.owners)
            page = [event_row(project, root, row) for row in rows]
            payloads = None
            if bodies:
                archive = ExecutionArchiveAdapter(repo, project)
                payloads = [archive._decode(tx, row)[0] for row in rows]
        yield page, payloads
        if len(rows) < BATCH:
            return
        cursor = rows[-1]["revision"], rows[-1]["position"]


def event_pages(journal, root):
    attempt = root["invocation_id"]
    with read_connection(journal.repo) as tx:
        authorize_attempts(journal.repo, journal.project, root["run_id"], [attempt])
        limits = _limits(tx, journal.project, root["run_id"], [attempt], None)[attempt]
    for events, _ in event_batches(journal, root, limits, bodies=False):
        yield events


def turn_pages(journal, root, selection=None):
    identity = root["invocation_id"]
    if selection is None:
        with snapshot(journal, root["run_id"], [root], turns=[identity]) as selected:
            yield from turn_pages(journal, root, selected[identity])
        return
    if selection.turns and selection.turns.exists():
        with selection.turns.open(encoding="utf-8") as stream:
            for page in batched(map(json.loads, stream), BATCH):
                authorize_attempts(journal.repo, journal.project, root["run_id"], selection.owners)
                yield [identity_row(row) for row in page]
