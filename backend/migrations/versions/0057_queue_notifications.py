"""Wake consumers for new work and released capacity, never for taking a slot."""

from alembic import op

revision = "0057_queue_notifications"
down_revision = "0056_execution_input_series"
branch_labels = None
depends_on = None


def _install(predicate):
    op.execute(f"""
        CREATE OR REPLACE FUNCTION web_queue_wake() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF {predicate} THEN
                PERFORM pg_notify('podgen_web_jobs', TG_TABLE_NAME);
            END IF;
            RETURN NULL;
        END;
        $$;
    """)


def upgrade():
    # A claim cannot create new work. Its future expiry is also covered
    # by the safety sweep even if the claiming consumer dies immediately.
    _install("NEW.status='queued' OR (TG_OP='UPDATE' AND OLD.status='running' AND NEW.status<>'running')")


def downgrade():
    _install("NEW.status IN ('queued','running') OR (TG_OP='UPDATE' AND OLD.status='running')")
