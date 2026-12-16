"""Write current execution descriptors only when their contents change."""

from pathlib import Path

from alembic import op

revision = "0055_execution_state_changes"
down_revision = "0054_repair_batches"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    # Retain the function's identity, grants, trigger and populated projections.
    original = Path(__file__).with_name("0036_current_execution_state.sql").read_text()
    start = original.index("CREATE FUNCTION project_execution_state(")
    stop = original.index("-- Replay once", start)
    op.execute(original[start:stop].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
