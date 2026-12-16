"""Reserve customer credits atomically and bind provider allowances to queue admissions."""

from pathlib import Path

from alembic import op

revision = "0051_workspace_funding"
down_revision = "0050_worker_leases"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    op.execute("""
    LOCK TABLE web_commands, web_auditions, web_credit_accounts IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT FROM web_credit_accounts) THEN
            RAISE EXCEPTION 'Retain workspace credit and supplier history. Roll back the application.';
        END IF;
    END $$;
    ALTER TABLE web_commands DROP COLUMN admission_id;
    ALTER TABLE web_auditions DROP COLUMN admission_id;
    DROP TABLE web_provider_dispatches, web_credit_entries, web_spend_admissions,
        web_purchases, web_credit_accounts;
    """)
