"""Freeze selected attempts. Stream immutable events and snapshot the mutable turn descriptors."""

import json
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid5

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.database import query
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import checked_node, read_connection

from . import access, metadata_access
from .archive import ExecutionArchiveAdapter
from .current_state import authorize_history, identity_row

BATCH = 64


@dataclass(frozen=True)
class Attempt:
    legacy_sequence: int
    revision: int
    turns: Path
    owners: tuple[UUID, ...]


@current_inputs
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
    # Two indexed end lookups per selected attempt. The legacy prefix can be
    # empty even on adopted runs. Don't probe the legacy event table per page.
    return {
        row["id"]: Attempt(row["legacy_sequence"], row["revision"], directory / str(row["id"]), ids)
        for row in query(
            tx,
            """SELECT a.id,
            COALESCE((SELECT max(sequence) FROM evaluation_invocation_events
              WHERE project_id=:p AND invocation_id=a.id),0) AS legacy_sequence,
            COALESCE((SELECT max(revision) FROM execution_entries
              WHERE project_id=:p AND run_id=:r AND attempt_id=a.id),0) AS revision
            FROM unnest(CAST(:ids AS uuid[])) AS a(id)""",
            p=project,
            r=run_id,
            ids=list(ids),
        ).mappings()
    }


def _turn_rows(tx, project, run_id, ids):
    """Merge two indexed streams. An adopted turn's current descriptor wins."""
    cursor, index = UUID(int=0), -1
    while True:
        rows = list(
            query(
                tx,
                """WITH old AS (
              SELECT * FROM evaluation_model_turns
              WHERE project_id=:p AND root_invocation_id=ANY(CAST(:ids AS uuid[]))
                AND (root_invocation_id,turn_index)>(:cursor,:index)
              ORDER BY root_invocation_id,turn_index LIMIT :batch
            ), current AS (
              SELECT attempt_id,step_index,descriptor FROM execution_step_states
              WHERE project_id=:p AND run_id=:r AND attempt_id=ANY(CAST(:ids AS uuid[]))
                AND (attempt_id,step_index)>(:cursor,:index)
              ORDER BY attempt_id,step_index LIMIT :batch
            )
            SELECT old.*,current.descriptor AS private_descriptor,
                COALESCE(current.attempt_id,old.root_invocation_id) AS owner,
                COALESCE(current.step_index,old.turn_index) AS ordinal
            FROM old FULL JOIN current ON old.root_invocation_id=current.attempt_id
                AND old.turn_index=current.step_index ORDER BY owner,ordinal LIMIT :batch""",
                p=project,
                r=run_id,
                ids=list(ids),
                cursor=cursor,
                index=index,
                batch=BATCH,
            ).mappings()
        )
        for row in rows:
            row = dict(row)
            cursor, index = row.pop("owner"), row.pop("ordinal")
            descriptor = row.pop("private_descriptor")
            yield cursor, descriptor if descriptor is not None else row
        if len(rows) < BATCH:
            return


@current_inputs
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


@current_inputs
def _old_events(repo, project, root, cursor, end):
    with read_connection(repo) as tx:
        access.run_access(repo, tx, project, root["run_id"])
        return [
            dict(row)
            for row in query(
                tx,
                """SELECT * FROM evaluation_invocation_events
            WHERE project_id=:p AND invocation_id=:a AND sequence>:cursor AND sequence<=:end
            ORDER BY sequence LIMIT :batch""",
                p=project,
                a=root["invocation_id"],
                cursor=cursor,
                end=end,
                batch=BATCH,
            ).mappings()
        ]


def _events(project, root, rows, base):
    for row in rows:
        for index, view in enumerate(row["archive_views"]):
            event = view.get("event")
            if event is not None:
                record_id = UUID(view["record_id"])
                yield (
                    dict(
                        project_id=project,
                        invocation_id=root["invocation_id"],
                        event_id=uuid5(record_id, "event/3"),
                        record_id=record_id,
                        event_kind=event["kind"],
                        source_turn_index=event.get("source_turn_index"),
                        sequence=base + row["revision"] * 128 + index,
                    ),
                    row,
                )


def _refs(events):
    return [RuntimeRef(record_kind="tool_execution", record_id=row["record_id"]) for row in events]


@current_inputs
def _event_entries(repo, project, root, cursor, limits, bodies):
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
        cursor = rows[-1]["revision"] if len(rows) == BATCH else limits.revision
        return cursor, rows


@current_inputs
def _project_events(repo, project, run_id, selected, group, rows):
    # A previous batch may have released this operation for a remote
    # object. Only immutable entries can cross that boundary.
    with read_connection(repo) as tx:
        authorize_attempts(repo, project, run_id, selected.owners)
        records = ExecutionArchiveAdapter(repo, project)._decode(
            tx, rows, _refs(group), include_payload=True, remember_bodies=False
        )
        return [records[event["record_id"]][1] for event in group]


def event_batches(journal, root, limits, *, bodies=True):
    """Return at most 64 events at a time, keeping legacy and private order."""
    cursor = -1
    while limits.legacy_sequence and cursor < limits.legacy_sequence:
        rows = _old_events(journal.repo, journal.project, root, cursor, limits.legacy_sequence)
        if not rows:
            break
        cursor = rows[-1]["sequence"]
        yield rows, journal.read_many(_refs(rows)) if bodies else None
    cursor = 0
    while cursor < limits.revision:
        cursor, rows = _event_entries(journal.repo, journal.project, root, cursor, limits, bodies)
        events = _events(journal.project, root, rows, limits.legacy_sequence)
        for group in batched(events, BATCH):
            page = [event for event, row in group]
            if bodies:
                selected = {row["entry_id"]: row for event, row in group}
                yield (
                    page,
                    _project_events(
                        journal.repo, journal.project, root["run_id"], limits, page, selected.values()
                    ),
                )
            else:
                authorize_attempts(journal.repo, journal.project, root["run_id"], limits.owners)
                yield page, None


def event_pages(journal, root):
    with snapshot(journal, root["run_id"], [root]) as selected:
        for events, _ in event_batches(journal, root, selected[root["invocation_id"]], bodies=False):
            yield events


def turn_pages(journal, root, selection=None):
    identity = root["invocation_id"]
    if selection is None:
        with snapshot(journal, root["run_id"], [root], turns=[identity]) as selected:
            yield from turn_pages(journal, root, selected[identity])
        return
    if selection.turns.exists():
        with selection.turns.open(encoding="utf-8") as stream:
            for page in batched(map(json.loads, stream), BATCH):
                authorize_attempts(journal.repo, journal.project, root["run_id"], selection.owners)
                yield [identity_row(row) for row in page]
