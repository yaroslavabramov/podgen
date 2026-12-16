"""Keep one source of writing attempts, steps and events."""

from pathlib import Path

from alembic import op

revision = "0061_single_journal"
down_revision = "0060_object_retirement"
branch_labels = None
depends_on = None


def upgrade():
    # Never discard a recorded provider interaction or present half of an
    # adopted run as a complete history. Historical experiments stay offline.
    op.execute("""
        LOCK TABLE evaluation_model_invocations, evaluation_model_turns,
            evaluation_invocation_events, execution_provider_calls, execution_tool_results IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM evaluation_model_invocations) OR EXISTS (SELECT FROM execution_provider_calls) THEN
                RAISE EXCEPTION 'Pre-release model history present. Keep this database as an archive and initialize a separate database.';
            END IF;
        END $$;
    """)
    op.execute(Path(__file__).with_suffix(".sql").read_text())
    op.execute("""
        DROP TABLE execution_tool_results, execution_provider_calls;
        DROP TABLE evaluation_invocation_events, evaluation_model_turns, evaluation_model_invocations;
        DROP FUNCTION bind_evaluation_event_turn();
        ALTER TABLE evaluation_writing_runs DROP COLUMN execution_storage;
    """)


def downgrade():
    raise NotImplementedError("Restore the pre-upgrade database to return to the dual journal.")
