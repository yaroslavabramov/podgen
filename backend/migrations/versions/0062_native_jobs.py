"""Procrastinate owns worker lifetime and serializes all commands for a project."""

from alembic import op

revision = "0062_native_jobs"
down_revision = "0061_single_journal"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        LOCK TABLE web_commands, web_auditions, procrastinate_jobs IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM procrastinate_jobs WHERE status='doing' AND task_name='podgen.deliver')
            THEN RAISE EXCEPTION 'Drain Procrastinate before upgrading'; END IF;
        END $$;
        UPDATE procrastinate_jobs d SET lock='web_commands:' || c.project_id::text
            FROM web_commands c WHERE d.id=c.delivery_id;
        UPDATE procrastinate_jobs d SET lock='web_auditions:' || a.project_id::text
            FROM web_auditions a WHERE d.id=a.delivery_id;
    """)
    for table in ("web_commands", "web_auditions"):
        op.execute(f"""
            DROP INDEX {table}_running;
            ALTER TABLE {table} DROP COLUMN claim_token, DROP COLUMN lease_until;
            CREATE INDEX {table}_running ON {table}(delivery_id) WHERE status='running';
        """)
    op.execute("""
        CREATE OR REPLACE FUNCTION web_deliver() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            lane text;
            prefix text := 'pod_';
            task procrastinate_job_to_defer_v2;
        BEGIN
            NEW.delivery_id := OLD.delivery_id;
            IF TG_OP = 'UPDATE' AND OLD.status='queued' THEN
                IF NEW.status='running' THEN RETURN NEW; END IF;
                IF NEW.status='queued' AND OLD.delivery_id IS NOT NULL
                    AND NEW.available_at=OLD.available_at THEN RETURN NEW; END IF;
                PERFORM procrastinate_cancel_job_v1(OLD.delivery_id, false, true);
            END IF;
            IF NEW.status<>'queued' THEN
                IF NEW.status<>'running' THEN NEW.delivery_id := NULL; END IF;
                RETURN NEW;
            END IF;
            IF NEW.initiator_id IS NULL THEN
                prefix := 'pod_' || left(md5(NEW.project_id::text || ':' || NEW.actor_id::text),24) || '_';
            END IF;
            IF TG_TABLE_NAME='web_auditions' THEN lane := 'preview';
            ELSIF NEW.operation='accept' THEN lane := 'accept';
            ELSIF NEW.resume_revision IS NOT NULL AND NOT NEW.research_ready THEN lane := 'poll';
            ELSE lane := 'episode';
            END IF;
            task := ROW(prefix || lane, 'podgen.deliver', 0,
                TG_TABLE_NAME || ':' || NEW.project_id::text, NULL, '{}'::jsonb, NEW.available_at, 'mutex');
            NEW.delivery_id := (procrastinate_defer_jobs_v2(ARRAY[task]))[1];
            RETURN NEW;
        END $$;
    """)


def downgrade():
    raise RuntimeError("Drain workers and restore the pre-0062 backup.")
