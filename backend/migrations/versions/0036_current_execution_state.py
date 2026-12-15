"""Maintain current descriptors atomically with immutable execution facts."""

from pathlib import Path

from alembic import op

revision = "0036_current_execution_state"
down_revision = "0035_acquisition_publication"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    raise RuntimeError("Current execution state requires an explicit reader rollback")
