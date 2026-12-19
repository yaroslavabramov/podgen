"""Drop source search scope dependencies; nothing reads them since withdrawals were removed."""

from alembic import op

revision = "0079_no_search_dependencies"
down_revision = "0078_no_withdrawals"


def upgrade():
    op.execute("DROP TABLE source_search_scope_dependencies")


def downgrade():
    raise RuntimeError("Restore the database backup from before 0079.")
