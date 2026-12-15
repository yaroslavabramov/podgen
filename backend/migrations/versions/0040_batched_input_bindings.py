"""Maintain immutable binding exceptions once per resource batch."""

from pathlib import Path

from alembic import op

revision = "0040_batched_input_bindings"
down_revision = "0039_input_bindings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    op.execute("""
        DROP TRIGGER project_binding_insert ON execution_input_resources;
        DROP TRIGGER project_binding_update ON execution_input_resources;
        DROP TRIGGER project_binding_delete ON execution_input_resources;
        DROP FUNCTION project_execution_binding_exceptions();
        DROP TABLE execution_binding_exceptions;
        DROP VIEW execution_unmatched_bindings;
        DROP INDEX execution_live_requirements;
    """)
    op.execute(Path(__file__).with_name("0039_input_bindings.sql").read_text())
