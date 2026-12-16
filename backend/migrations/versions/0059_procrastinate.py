"""Deliver commands through Procrastinate. Existing queued work keeps its due time."""

from alembic import op
from procrastinate.schema import SchemaManager

revision = "0059_procrastinate"
down_revision = "0058_generation"
branch_labels = None
depends_on = None


def upgrade():
    # Vendored by the pinned distribution. Upgrade this schema through subsequent migrations.
    op.get_bind().exec_driver_sql(SchemaManager.get_schema().replace("%", "%%"))
    for table in ("web_commands", "web_auditions"):
        op.execute(f"""
            DROP TRIGGER wake_workers ON {table};
            DROP INDEX {table}_last_claim;
            ALTER TABLE {table} ADD COLUMN delivery_id bigint;
            CREATE UNIQUE INDEX {table}_delivery ON {table}(delivery_id) WHERE delivery_id IS NOT NULL;
        """)
    op.execute("""
        DROP FUNCTION web_queue_wake();

        -- Only the transition of an authorized domain row can enqueue work.
        -- Service roles cannot pass an arbitrary task name or payload to this trigger.
        CREATE FUNCTION web_deliver() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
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
            -- A handoff can commit before the previous consumer acknowledges it.
            -- Route-local mutexes allow the next consumer to act on the notification.
            -- The domain's unique running index still serializes commands across routes.
            task := ROW(prefix || lane, 'podgen.deliver', 0,
                lane || ':' || NEW.project_id::text, NULL, '{}'::jsonb, NEW.available_at, 'mutex');
            NEW.delivery_id := (procrastinate_defer_jobs_v2(ARRAY[task]))[1];
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION web_deliver() FROM PUBLIC;
    """)
    for table, key in (("web_commands", "command_id"), ("web_auditions", "audition_id")):
        op.execute(f"""
            CREATE TRIGGER deliver BEFORE INSERT OR UPDATE OF status,available_at,delivery_id
                ON {table} FOR EACH ROW EXECUTE FUNCTION web_deliver();
            DO $$ DECLARE pending record;
            BEGIN
                FOR pending IN SELECT project_id,{key} FROM {table} WHERE status='queued'
                               ORDER BY available_at,created_at,{key}
                LOOP
                    UPDATE {table} SET status='queued'
                        WHERE project_id=pending.project_id AND {key}=pending.{key};
                END LOOP;
            END $$;
        """)


def downgrade():
    raise RuntimeError("Drain workers and restore the pre-0059 backup.")
