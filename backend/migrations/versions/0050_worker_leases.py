"""Keep expiring claims on the authoritative command and preview rows."""

from alembic import op

revision = "0050_worker_leases"
down_revision = "0049_media_integrity"
branch_labels = None
depends_on = None

# Values are frozen schema identifiers, never supplied by a client.
_QUEUES = (
    (
        "web_commands",
        "command_id",
        "web_command_queue",
        "'queued','running','succeeded','failed','interrupted'",
    ),
    (
        "web_auditions",
        "audition_id",
        "web_auditions_queue",
        "'prepared','queued','running','completed','failed','interrupted'",
    ),
)


def upgrade():
    op.execute("""
    CREATE FUNCTION web_queue_wake() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.status IN ('queued','running') OR (TG_OP='UPDATE' AND OLD.status='running') THEN
            PERFORM pg_notify('podgen_web_jobs', TG_TABLE_NAME);
        END IF;
        RETURN NULL;
    END;
    $$;
    ALTER TABLE web_commands ADD COLUMN resume_revision bigint CHECK (resume_revision >= 0);
    ALTER TABLE web_auditions ADD COLUMN confirmation_version bigint NOT NULL DEFAULT 0
        CHECK (confirmation_version >= 0);

    -- Drain old consumers before upgrade. A former running job has no provable
    -- lease and must never issue another paid call just because a process starts.
    UPDATE web_commands SET status='interrupted', error_code='worker_interrupted',
        finished_at=now() WHERE status='running';
    UPDATE web_auditions SET confirmation_version=1 WHERE status='interrupted';
    UPDATE web_auditions SET status='interrupted', error_code='worker_interrupted',
        confirmation_version=1, updated_at=now() WHERE status='running';
    """)
    for table, identity, old_index, statuses in _QUEUES:
        op.execute(f"""
        ALTER TABLE {table}
            ADD COLUMN available_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            ADD COLUMN claimed_at timestamptz,
            ADD COLUMN lease_until timestamptz,
            ADD COLUMN claim_token uuid,
            DROP CONSTRAINT {table}_status_check,
            ADD CONSTRAINT {table}_status_check CHECK (status IN ({statuses},'cancelled')),
            ADD CONSTRAINT {table}_lease CHECK (
                (status='running' AND claim_token IS NOT NULL AND lease_until IS NOT NULL AND claimed_at IS NOT NULL)
                OR (status<>'running' AND claim_token IS NULL AND lease_until IS NULL));
        DROP INDEX {old_index};
        CREATE INDEX {table}_ready ON {table}(project_id,available_at,created_at,{identity})
            WHERE status='queued';
        CREATE UNIQUE INDEX {table}_running ON {table}(project_id) WHERE status='running';
        CREATE INDEX {table}_expiry ON {table}(lease_until) WHERE status='running';
        CREATE INDEX {table}_last_claim ON {table}(project_id,claimed_at DESC) WHERE claimed_at IS NOT NULL;
        CREATE TRIGGER wake_workers AFTER INSERT OR UPDATE OF status,available_at ON {table}
            FOR EACH ROW EXECUTE FUNCTION web_queue_wake();
        """)


def downgrade():
    op.execute("""
    LOCK TABLE web_commands, web_auditions IN ACCESS EXCLUSIVE MODE;
    DO $$ BEGIN
        IF EXISTS (SELECT FROM web_commands WHERE status IN ('running','cancelled') OR resume_revision IS NOT NULL)
            OR EXISTS (SELECT FROM web_auditions WHERE status IN ('running','cancelled') OR confirmation_version>0) THEN
            RAISE EXCEPTION 'Retain command state and preview confirmations. Roll back the application.';
        END IF;
    END $$;
    """)
    for table, _, old_index, statuses in _QUEUES:
        op.execute(f"""
        DROP TRIGGER wake_workers ON {table};
        DROP INDEX {table}_running;
        ALTER TABLE {table}
            DROP CONSTRAINT {table}_status_check,
            ADD CONSTRAINT {table}_status_check CHECK (status IN ({statuses})),
            DROP CONSTRAINT {table}_lease,
            DROP COLUMN available_at,
            DROP COLUMN claimed_at,
            DROP COLUMN lease_until,
            DROP COLUMN claim_token;
        CREATE INDEX {old_index} ON {table}(project_id,actor_id,created_at) WHERE status='queued';
        """)
    op.execute("""
    ALTER TABLE web_commands DROP COLUMN resume_revision;
    ALTER TABLE web_auditions DROP COLUMN confirmation_version;
    DROP FUNCTION web_queue_wake();
    """)
