"""Version collaboration rights and retain the human principal on customer actions."""

from alembic import op

revision = "0048_workspace_access"
down_revision = "0047_hosted_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE web_memberships (
        project_id uuid NOT NULL REFERENCES web_workspaces,
        account_id uuid NOT NULL REFERENCES web_accounts,
        role text NOT NULL CHECK (role IN ('owner','editor','viewer')),
        can_spend boolean NOT NULL,
        revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
        revoked_at timestamptz,
        PRIMARY KEY (project_id,account_id),
        CHECK (role <> 'owner' OR (can_spend AND revoked_at IS NULL)),
        CHECK (role <> 'viewer' OR NOT can_spend)
    );
    CREATE UNIQUE INDEX web_single_owner ON web_memberships(project_id) WHERE role='owner';
    CREATE INDEX web_my_workspaces ON web_memberships(account_id,project_id) WHERE revoked_at IS NULL;
    INSERT INTO web_memberships(project_id,account_id,role,can_spend)
        SELECT project_id,owner_id,'owner',true FROM web_workspaces;

    CREATE TABLE web_security_events (
        event_id uuid PRIMARY KEY,
        project_id uuid REFERENCES web_workspaces,
        initiator_id uuid REFERENCES web_accounts,
        operator_name text,
        event_type text NOT NULL,
        subject_id uuid NOT NULL,
        details jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (num_nonnulls(initiator_id,operator_name) = 1)
    );
    CREATE INDEX web_workspace_audit ON web_security_events(project_id,created_at DESC,event_id DESC);
    CREATE TRIGGER immutable_web_security_events BEFORE UPDATE OR DELETE ON web_security_events
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

    ALTER TABLE web_show_revisions ADD COLUMN initiator_id uuid REFERENCES web_accounts;
    ALTER TABLE web_episodes ADD COLUMN initiator_id uuid REFERENCES web_accounts,
        ADD COLUMN request_hash text;
    ALTER TABLE web_commands ADD COLUMN initiator_id uuid REFERENCES web_accounts,
        ADD COLUMN grant_revision bigint, ADD COLUMN request_hash text,
        ADD CHECK ((initiator_id IS NULL) = (grant_revision IS NULL));
    ALTER TABLE web_auditions ADD COLUMN prepared_by uuid REFERENCES web_accounts,
        ADD COLUMN initiator_id uuid REFERENCES web_accounts, ADD COLUMN grant_revision bigint,
        ADD CHECK ((initiator_id IS NULL) = (grant_revision IS NULL));
    """)


def downgrade():
    op.execute("""
    LOCK TABLE web_workspaces IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT FROM web_workspaces) OR EXISTS (SELECT FROM web_security_events) THEN
            RAISE EXCEPTION 'Retain workspace permissions and history. Roll back the application.';
        END IF;
    END $$;
    ALTER TABLE web_auditions DROP COLUMN grant_revision, DROP COLUMN initiator_id, DROP COLUMN prepared_by;
    ALTER TABLE web_commands DROP COLUMN grant_revision, DROP COLUMN initiator_id, DROP COLUMN request_hash;
    ALTER TABLE web_episodes DROP COLUMN initiator_id, DROP COLUMN request_hash;
    ALTER TABLE web_show_revisions DROP COLUMN initiator_id;
    DROP TABLE web_security_events, web_memberships;
    """)
