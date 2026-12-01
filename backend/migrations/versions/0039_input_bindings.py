"""Verify immutable input bindings when their expansion is written."""

from pathlib import Path

from alembic import op

revision = "0039_input_bindings"
down_revision = "0038_web_waveforms"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    op.execute("""
        DROP TRIGGER verify_input_binding ON execution_input_resources;
        DROP FUNCTION verify_execution_input_binding();
        ALTER TABLE execution_input_resources DROP COLUMN verified_binding;
        DROP FUNCTION execution_binding_matches(execution_input_resources);
        DROP INDEX execution_live_requirements;
    """)
