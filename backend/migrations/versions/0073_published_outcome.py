"""The immutable writing outcome is the published result of the editorial cycle."""

from alembic import op

revision = "0073_published_outcome"
down_revision = "0072_writing_records"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("writing_outcome_validations")


def downgrade():
    raise RuntimeError("Restore a backup to recover the deleted certificates.")
