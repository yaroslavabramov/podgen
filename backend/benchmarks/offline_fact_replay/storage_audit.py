"""Physical storage evidence, collected outside the measured product operation."""

TABLES = (
    "execution_attempt_states",
    "execution_step_states",
    "runtime_records",
    "runtime_runtime_refs",
    "runtime_blob_refs",
    "protected_byte_hashes",
    "writing_inputs",
    "writing_records",
    "blobs",
    "execution_entries",
    "writing_usage",
    "execution_objects",
    "semantic_execution_links",
)


def snapshot(database, project, run_id):
    # A raw connection avoids adding audit SQL to SQLAlchemy's product counters.
    # The replay owns this database; server phase counters reset before the run.
    connection = database.engine.raw_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute(
                "SELECT EXISTS (SELECT FROM execution_entries WHERE project_id=%s AND run_id=%s)",
                (project, run_id),
            )
            result = dict(has_checkpoints=cursor.fetchone()[0], tables={})
            for table in TABLES:
                # Only fixed identifiers from TABLES enter this SQL expression.
                cursor.execute(f"SELECT count(*) FROM {table} WHERE project_id=%s", (project,))
                stats = dict(rows=cursor.fetchone()[0])
                result["tables"][table] = stats
            for table in ("blobs", "execution_objects"):
                cursor.execute(
                    f"SELECT coalesce(sum(byte_length),0) FROM {table} WHERE project_id=%s", (project,)
                )
                result["tables"][table]["registered_bytes"] = int(cursor.fetchone()[0])
            return result
    finally:
        connection.rollback()
        connection.close()


def verify(before, after):
    assert after["has_checkpoints"], "missing_execution_checkpoints"
    return dict(
        scope="project rows; audit SQL excluded from product timings and query counters",
        before=before,
        after=after,
        row_growth={
            table: after["tables"][table]["rows"] - before["tables"][table]["rows"] for table in TABLES
        },
    )
