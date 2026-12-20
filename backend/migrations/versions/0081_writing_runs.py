"""Name the writing run table after what it holds: every episode writes through it."""

from alembic import op

revision = "0081_writing_runs"
down_revision = "0080_no_artifact_catalogs"


def upgrade():
    op.execute("ALTER TABLE evaluation_writing_runs RENAME TO writing_runs")
    op.execute("ALTER INDEX evaluation_writing_runs_pkey RENAME TO writing_runs_pkey")


def downgrade():
    raise RuntimeError("Restore the database backup from before 0081.")
