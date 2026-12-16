"""Separate federated human identities from isolated project executors."""

from alembic import op

revision = "0047_hosted_identity"
down_revision = "0046_episode_milestones"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE web_accounts (
        account_id uuid PRIMARY KEY,
        issuer text COLLATE "C" NOT NULL CHECK (octet_length(issuer) BETWEEN 1 AND 1024),
        subject text COLLATE "C" NOT NULL CHECK (octet_length(subject) BETWEEN 1 AND 255),
        created_at timestamptz NOT NULL DEFAULT now(),
        suspended_at timestamptz,
        UNIQUE (issuer,subject)
    );

    CREATE TABLE web_login_attempts (
        state_hash bytea PRIMARY KEY CHECK (octet_length(state_hash) = 32),
        browser_hash bytea NOT NULL CHECK (octet_length(browser_hash) = 32),
        provider_hash bytea NOT NULL CHECK (octet_length(provider_hash) = 32),
        expires_at timestamptz NOT NULL
    );
    CREATE INDEX web_login_expiry ON web_login_attempts(expires_at);

    CREATE TABLE web_sessions (
        token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
        account_id uuid NOT NULL REFERENCES web_accounts,
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
        revoked_at timestamptz
    );
    CREATE INDEX web_session_account ON web_sessions(account_id) WHERE revoked_at IS NULL;
    CREATE INDEX web_session_expiry ON web_sessions(expires_at);

    CREATE TABLE web_workspaces (
        project_id uuid PRIMARY KEY REFERENCES projects,
        actor_id uuid NOT NULL UNIQUE,
        owner_id uuid NOT NULL UNIQUE REFERENCES web_accounts,
        created_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (project_id,actor_id) REFERENCES project_members
    );
    CREATE TRIGGER immutable_web_workspace BEFORE UPDATE OR DELETE ON web_workspaces
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

    CREATE TABLE web_workspace_presets (
        project_id uuid NOT NULL REFERENCES web_workspaces,
        bundle_hash text NOT NULL CHECK (bundle_hash ~ '^[0-9a-f]{64}$'),
        body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'array'),
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (project_id,bundle_hash)
    );
    CREATE TRIGGER immutable_web_workspace_presets BEFORE UPDATE OR DELETE ON web_workspace_presets
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();
    """)


def downgrade():
    op.execute("""
    LOCK TABLE web_accounts IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT FROM web_accounts) THEN
            RAISE EXCEPTION 'Retain customer identities. Roll back to a compatible application.';
        END IF;
    END $$;
    DROP TABLE web_workspace_presets, web_workspaces, web_sessions, web_login_attempts, web_accounts;
    """)
