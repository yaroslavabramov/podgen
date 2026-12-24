"""Drop the links from step results to journal entries: results already name the entries they cite."""

from alembic import op

revision = "0082_no_execution_links"
down_revision = "0081_writing_runs"


def upgrade():
    op.execute("DROP TABLE semantic_execution_links")


def downgrade():
    raise RuntimeError("Restore the database backup from before 0082.")
