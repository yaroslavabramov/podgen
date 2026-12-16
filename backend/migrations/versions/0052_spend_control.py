"""A transaction fence for all new hosted paid work."""

from alembic import op

revision = "0052_spend_control"
down_revision = "0051_workspace_funding"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE web_spend_control (
        singleton boolean PRIMARY KEY CHECK (singleton),
        enabled boolean NOT NULL,
        revision bigint NOT NULL CHECK (revision >= 0)
    );
    INSERT INTO web_spend_control VALUES (true, true, 0);
    """)


def downgrade():
    op.execute("""
    LOCK TABLE web_spend_control IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF NOT EXISTS (SELECT FROM web_spend_control WHERE enabled) THEN
            RAISE EXCEPTION 'Keep spending paused during rollback. Do not remove the fence.';
        END IF;
    END $$;
    DROP TABLE web_spend_control;
    """)
