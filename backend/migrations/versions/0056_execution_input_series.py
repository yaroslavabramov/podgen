"""Store additions to a cumulative input set once per immutable series."""

from pathlib import Path

from alembic import op

revision = "0056_execution_input_series"
down_revision = "0055_execution_state_changes"
branch_labels = None
depends_on = None

_BINDINGS = Path(__file__).with_name("0040_batched_input_bindings.sql")


def upgrade():
    # Validate the transition table with the same predicate as the retained
    # view. Rejoining that view to every inserted row can rescan a full series.
    original = _BINDINGS.read_text()
    start = original.index("CASE r.resource_kind")
    predicate = original[start : original.index(";", start)]
    op.execute(Path(__file__).with_suffix(".sql").read_text().format(unmatched=predicate))


def downgrade():
    op.execute(Path(__file__).with_suffix(".down.sql").read_text())
    original = _BINDINGS.read_text()
    start = original.index("CREATE FUNCTION project_execution_binding_exceptions(")
    stop = original.index("CREATE TRIGGER project_binding_insert", start)
    op.execute(original[start:stop].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
