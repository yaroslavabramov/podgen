"""Read the current writing status, usage totals and immutable events."""

from uuid import uuid5

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one
from podgen.persistence.execution import live
from podgen.persistence.execution.entry_denials import ENTRY_DENIED
from podgen.persistence.project_access import member_sql
from podgen.persistence.read_authorization import read_connection

from . import access, metadata_access
from .current_state import identity_row as identity_row


def head(repo, project, run_id):
    with read_connection(repo) as tx:
        row = one(
            tx,
            f"""
            SELECT m.role AS reader_role, ({ENTRY_DENIED}) AS denied,
                e.revision, e.entry_id AS last_entry_id, e.last_input_id,
                a.attempt_id AS active_attempt_id, coalesce(s.step_id,a.attempt_id) AS active_step_id,
                s.step_index, a.descriptor->>'status' AS phase,
                (SELECT coalesce(jsonb_object_agg(metric,total),'{{}}'::jsonb)
                   FROM (SELECT k AS metric,sum(v::bigint) AS total
                     FROM writing_usage u CROSS JOIN LATERAL jsonb_each_text(u.amounts) f(k,v)
                     WHERE u.project_id=:p AND u.run_id=:r GROUP BY k) totals) AS accounting
            FROM evaluation_writing_runs w
            CROSS JOIN ({member_sql(repo, project)}) m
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
        live.authorize(repo, tx, project, row["last_input_id"])
        if "generation_calls" in row["accounting"]:
            row["accounting"].setdefault("output_reserved", 0)
        row["accounting"].setdefault("uncertain_calls", 0)
        return {key: value for key, value in row.items() if key not in ("reader_role", "denied")}


def step_records(repo, project, run_id, *, attempt_id, step_id):
    restriction = " AND e.step_id=:step" if step_id is not None else ""
    with read_connection(repo) as tx:
        rows = metadata_access.read_entries(
            repo,
            tx,
            project,
            """e.entry_id,e.run_id,e.last_input_id,e.revision,c.position,c.record_id,c.record_kind,
               c.event_kind,c.source_turn_index""",
            f"""e.run_id=:r AND e.attempt_id=:attempt{restriction}
               ORDER BY e.revision,c.position""",
            r=run_id,
            attempt=attempt_id,
            step=step_id,
        )
        if not rows:
            access.run_access(repo, tx, project, run_id)
        return rows


def turns(journal, root):
    from .current_state import read_turns

    return read_turns(journal.repo, journal, root)


def events(journal, root, *, turn_index=None):
    from .archive_pages import event_row

    attempt = root["invocation_id"]
    rows = step_records(
        journal.repo,
        journal.project,
        root["run_id"],
        attempt_id=attempt,
        step_id=uuid5(attempt, f"source-turn:{turn_index}") if turn_index is not None else None,
    )
    return [
        event_row(journal.project, root, row)
        for row in rows
        if row["event_kind"] is not None and (turn_index is None or row["source_turn_index"] == turn_index)
    ]


def turn(journal, root, index):
    from .current_state import read_turns

    rows = read_turns(journal.repo, journal, root, index=index)
    return rows[0] if rows else None
