"""Read the current writing status, usage totals and immutable events."""

from uuid import UUID, uuid5

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.execution import live
from podgen.persistence.execution.entry_denials import ENTRY_DENIED
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import read_connection

from . import access, metadata_access
from .current_state import identity_row as identity_row


@current_inputs
def head(repo, project, run_id):
    with read_connection(repo) as tx:
        row = one(
            tx,
            f"""
            SELECT m.role AS reader_role, ({ENTRY_DENIED}) AS denied,
                e.revision, e.entry_id AS last_entry_id, e.input_set_id,
                a.attempt_id AS active_attempt_id, coalesce(s.step_id,a.attempt_id) AS active_step_id,
                s.step_index, a.descriptor->>'status' AS phase,
                (SELECT coalesce(jsonb_object_agg(metric,total),'{{}}'::jsonb)
                   FROM (SELECT k AS metric,sum(v::bigint) AS total
                     FROM writing_usage u CROSS JOIN LATERAL jsonb_each_text(u.amounts) f(k,v)
                     WHERE u.project_id=:p AND u.run_id=:r GROUP BY k) totals) AS accounting
            FROM evaluation_writing_runs w
            JOIN project_members m ON m.project_id=w.project_id AND m.actor_id=:actor
            LEFT JOIN LATERAL (SELECT * FROM execution_entries
                WHERE project_id=w.project_id AND run_id=w.run_id ORDER BY revision DESC LIMIT 1) e ON true
            LEFT JOIN LATERAL (SELECT attempt_id,descriptor FROM execution_attempt_states
                WHERE project_id=w.project_id AND run_id=w.run_id ORDER BY revision DESC LIMIT 1) a ON true
            LEFT JOIN LATERAL (SELECT step_id,step_index FROM execution_step_states
                WHERE project_id=w.project_id AND run_id=w.run_id AND attempt_id=a.attempt_id
                ORDER BY step_index DESC LIMIT 1) s ON true
            WHERE w.project_id=:p AND w.run_id=:r""",
            p=project,
            r=run_id,
            actor=repo.actor_id,
        )
        if row is None or row["denied"]:
            raise AccessDenied()
        metadata_access.remember_role(repo, tx, project, row["reader_role"])
        if row["last_entry_id"] is None:
            return None
        live.authorize(repo, tx, project, row["input_set_id"])
        if "generation_calls" in row["accounting"]:
            row["accounting"].setdefault("output_reserved", 0)
        row["accounting"].setdefault("uncertain_calls", 0)
        return {key: value for key, value in row.items() if key not in ("reader_role", "denied")}


@current_inputs
def facts(repo, project, run_id, *, attempt_id=None, step_id=None):
    with read_connection(repo) as tx:
        restriction = " AND e.step_id=:step" if step_id is not None else ""
        columns = "e.entry_id,e.run_id,e.revision,e.checkpoint_kind,e.attempt_id,e.step_id,e.step_index,e.input_set_id,e.archive_views"
        rows = metadata_access.read_entries(
            repo,
            tx,
            project,
            columns,
            """e.run_id=:r AND (CAST(:attempt AS uuid) IS NULL OR e.attempt_id=:attempt)"""
            + restriction
            + " ORDER BY e.revision",
            r=run_id,
            attempt=attempt_id,
            step=step_id,
        )
        if not rows:
            access.run_access(repo, tx, project, run_id)
        return [
            {k: v for k, v in row.items() if k not in ("run_id", "reader_role", "run_actor", "denied")}
            for row in rows
        ]


def turns(journal, root):
    from .current_state import read_turns

    return read_turns(journal.repo, journal, root)


def event_rows(project, root, entries):
    """Use the checkpoint revision and view position as stable event order."""
    for fact in entries:
        for index, view in enumerate(fact["archive_views"]):
            if (event := view.get("event")) is None:
                continue
            record_id = UUID(view["record_id"])
            yield (
                dict(
                    project_id=project,
                    invocation_id=root["invocation_id"],
                    event_id=uuid5(record_id, "event/3"),
                    record_id=record_id,
                    event_kind=event["kind"],
                    source_turn_index=event.get("source_turn_index"),
                    sequence=fact["revision"] * 128 + index,
                ),
                fact,
            )


def events(journal, root, *, turn_index=None):
    entries = facts(
        journal.repo,
        journal.project,
        root["run_id"],
        attempt_id=root["invocation_id"],
        step_id=uuid5(root["invocation_id"], f"source-turn:{turn_index}") if turn_index is not None else None,
    )
    return [
        event
        for event, _ in event_rows(journal.project, root, entries)
        if turn_index is None or event["source_turn_index"] == turn_index
    ]


def turn(journal, root, index):
    from .current_state import read_turns

    rows = read_turns(journal.repo, journal, root, index=index)
    return rows[0] if rows else None
