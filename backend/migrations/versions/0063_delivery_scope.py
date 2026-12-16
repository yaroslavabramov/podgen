"""Give acceptance and research observations their own episode-scoped mutex."""

from alembic import op

revision = "0063_delivery_scope"
down_revision = "0062_native_jobs"


def upgrade():
    op.execute("""
        LOCK TABLE web_commands, web_auditions, procrastinate_jobs IN ACCESS EXCLUSIVE MODE;
        UPDATE procrastinate_jobs d SET lock='control:' || c.project_id::text || ':' || c.run_id::text
        FROM web_commands c WHERE d.id=c.delivery_id AND d.status='todo'
          AND (c.operation='accept' OR (c.resume_revision IS NOT NULL AND NOT c.research_ready));
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION web_deliver() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            lane text;
            mutex text;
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
            mutex := TG_TABLE_NAME || ':' || NEW.project_id::text;
            IF lane IN ('accept','poll') THEN
                mutex := 'control:' || NEW.project_id::text || ':' || NEW.run_id::text;
            END IF;
            task := ROW(prefix || lane, 'podgen.deliver', 0,
                mutex, NULL, '{}'::jsonb, NEW.available_at, 'mutex');
            NEW.delivery_id := (procrastinate_defer_jobs_v2(ARRAY[task]))[1];
            RETURN NEW;
        END $$;
    """)


def downgrade():
    raise RuntimeError("Drain workers and restore the pre-0063 backup.")
