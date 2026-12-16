"""Retire workspace billing and retain only generation request identities online."""

from alembic import op

revision = "0058_generation"
down_revision = "0057_queue_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE web_memberships DROP COLUMN can_spend,
        ADD CONSTRAINT web_owner_active CHECK (role <> 'owner' OR revoked_at IS NULL);

    CREATE TABLE web_generation_requests (
        project_id uuid NOT NULL REFERENCES web_workspaces,
        target_id uuid NOT NULL,
        job_id uuid NOT NULL,
        action text NOT NULL,
        physical_id text NOT NULL CHECK (length(physical_id) BETWEEN 1 AND 512),
        PRIMARY KEY (project_id,action,physical_id)
    );
    CREATE INDEX web_generation_by_target ON web_generation_requests(project_id,target_id,action);
    INSERT INTO web_generation_requests
        SELECT d.project_id,p.target_id,a.job_id,d.action,d.physical_id
        FROM web_provider_dispatches d
        JOIN web_spend_admissions a USING(project_id,admission_id)
        JOIN web_purchases p USING(project_id,purchase_key);
    ALTER TABLE web_commands DROP COLUMN admission_id,
        ADD COLUMN research_ready boolean NOT NULL DEFAULT false,
        ADD CONSTRAINT research_ready_has_resume CHECK (NOT research_ready OR resume_revision IS NOT NULL);
    ALTER TABLE web_auditions DROP COLUMN admission_id;

    -- Old installations retain all account history outside the service search path.
    -- A clean installation needs neither the tables nor the archival schema.
    DO $archive$
    BEGIN
        IF EXISTS (SELECT FROM web_credit_accounts) THEN
            CREATE SCHEMA podgen_legacy_billing;
            REVOKE ALL ON SCHEMA podgen_legacy_billing FROM PUBLIC;
            -- No archival reference may pin a live workspace or membership.
            ALTER TABLE web_credit_accounts DROP CONSTRAINT web_credit_accounts_project_id_fkey;
            ALTER TABLE web_spend_admissions
                DROP CONSTRAINT web_spend_admissions_project_id_initiator_id_fkey;
            ALTER TABLE web_credit_accounts SET SCHEMA podgen_legacy_billing;
            ALTER TABLE web_purchases SET SCHEMA podgen_legacy_billing;
            ALTER TABLE web_spend_admissions SET SCHEMA podgen_legacy_billing;
            ALTER TABLE web_credit_entries SET SCHEMA podgen_legacy_billing;
            ALTER TABLE web_provider_dispatches SET SCHEMA podgen_legacy_billing;
        ELSE
            DROP TABLE web_provider_dispatches, web_credit_entries, web_spend_admissions,
                web_purchases, web_credit_accounts;
        END IF;
    END $archive$;
    """)


def downgrade():
    raise RuntimeError("Restore the pre-upgrade backup to recover billing and individual spend grants.")
