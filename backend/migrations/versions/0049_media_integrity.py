"""Bind verified audio ranges and explicit operator-approved catalog publications."""

from alembic import op

revision = "0049_media_integrity"
down_revision = "0048_workspace_access"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE media_block_hashes (
        project_id uuid NOT NULL,
        storage_key text NOT NULL,
        block_bytes integer NOT NULL CHECK (block_bytes = 262144),
        hashes bytea NOT NULL CHECK (octet_length(hashes) % 32 = 0),
        PRIMARY KEY (project_id,storage_key),
        FOREIGN KEY (project_id,storage_key) REFERENCES blobs(project_id,storage_key)
    );
    CREATE TRIGGER immutable_media_block_hashes BEFORE UPDATE OR DELETE ON media_block_hashes
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

    CREATE TABLE web_voice_catalog (
        sample_key text PRIMARY KEY CHECK (sample_key ~ '^[0-9a-f]{64}$'),
        project_id uuid NOT NULL,
        published_by uuid NOT NULL,
        profile_hash text NOT NULL CHECK (profile_hash ~ '^[0-9a-f]{64}$'),
        voice_id text NOT NULL,
        details jsonb NOT NULL CHECK (jsonb_typeof(details) = 'object'),
        created_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (project_id,sample_key) REFERENCES web_voice_samples(project_id,sample_key)
    );
    CREATE INDEX web_catalog_profiles ON web_voice_catalog(profile_hash,voice_id);
    CREATE TRIGGER immutable_web_voice_catalog BEFORE UPDATE OR DELETE ON web_voice_catalog
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

    CREATE TABLE web_voice_catalog_revocations (
        sample_key text PRIMARY KEY REFERENCES web_voice_catalog,
        revoked_by uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TRIGGER immutable_web_voice_catalog_revocations BEFORE UPDATE OR DELETE ON web_voice_catalog_revocations
        FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();
    """)


def downgrade():
    op.execute("""
    LOCK TABLE web_voice_catalog IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT FROM web_voice_catalog) THEN
            RAISE EXCEPTION 'Retain catalog publications and withdrawals. Roll back the application.';
        END IF;
    END $$;
    DROP TABLE web_voice_catalog_revocations, web_voice_catalog, media_block_hashes;
    """)
