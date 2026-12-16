"""Keep a global job claim in one test from consuming earlier tests' work."""

from contextlib import contextmanager

from podgen.persistence.database import query


@contextmanager
def isolate_queue(database):
    """Enter before enqueueing jobs for this test. Workers skip these locks."""
    with database.transaction() as tx:
        query(tx, "SELECT id FROM procrastinate_jobs WHERE status IN ('todo','doing') FOR UPDATE")
        for table in ("web_commands", "web_auditions"):
            query(
                tx,
                f"""SELECT 1 FROM {table} q JOIN web_workspaces w USING(project_id)
                WHERE q.status IN ('queued','running') FOR UPDATE OF q""",
            )
        yield
