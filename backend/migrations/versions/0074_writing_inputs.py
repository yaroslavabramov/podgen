"""Point writing steps directly at the last input admitted to their run."""

from alembic import op

revision = "0074_writing_inputs"
down_revision = "0073_published_outcome"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        LOCK TABLE evaluation_writing_runs, execution_entries, execution_input_sets,
            writing_bindings, runtime_records, execution_record_withdrawals IN ACCESS EXCLUSIVE MODE;

        CREATE TABLE writing_inputs (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            project_id uuid NOT NULL,
            run_id uuid NOT NULL,
            owner_project_id uuid NOT NULL REFERENCES projects,
            resource_kind text NOT NULL CHECK (resource_kind IN ('artifact','runtime','blob','catalog')),
            identity text NOT NULL,
            binding jsonb NOT NULL,
            generation bigint,
            FOREIGN KEY (project_id,run_id) REFERENCES evaluation_writing_runs(project_id,run_id),
            UNIQUE (project_id,run_id,id),
            UNIQUE (project_id,run_id,resource_kind,identity,owner_project_id)
        );
        INSERT INTO writing_inputs(project_id,run_id,owner_project_id,resource_kind,identity,binding,generation)
        SELECT project_id,run_id,owner_project_id,resource_kind,identity,binding,generation
        FROM writing_bindings WHERE resource_kind <> 'binding'
        ORDER BY generation;
        -- Preserve the original source boundary of pre-release runtime records
        -- as ordinary provenance links before retiring their extra columns.
        WITH sources AS (
            SELECT project_id,execution_run_id AS run_id,execution_input_set_id AS input_set_id,
                   record_id,gen_random_uuid() AS entry_id
            FROM runtime_records WHERE execution_run_id IS NOT NULL
        ), saved AS (
            INSERT INTO execution_entries(project_id,run_id,entry_id,revision,checkpoint_kind,
                                          operation_id,attempt_id,input_set_id)
            SELECT s.project_id,s.run_id,s.entry_id,
                   coalesce((SELECT max(revision) FROM execution_entries e
                             WHERE e.project_id=s.project_id AND e.run_id=s.run_id),0)
                   +row_number() OVER (PARTITION BY s.project_id,s.run_id ORDER BY s.record_id),
                   'observation',gen_random_uuid(),gen_random_uuid(),s.input_set_id
            FROM sources s RETURNING project_id,run_id,entry_id,input_set_id
        )
        INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
        SELECT r.project_id,r.record_id,s.entry_id
        FROM sources r JOIN saved s USING(project_id,entry_id);
        SET CONSTRAINTS ALL IMMEDIATE;
        ALTER TABLE execution_entries ADD COLUMN last_input_id bigint;
        ALTER TABLE execution_entries DISABLE TRIGGER immutable_execution_entry;
        WITH bounds AS (
            SELECT s.project_id,s.run_id,s.set_id,
                max(max(i.id)) OVER (PARTITION BY s.project_id,s.run_id ORDER BY s.generation) AS last_input_id
            FROM execution_input_sets s LEFT JOIN writing_inputs i USING(project_id,run_id,generation)
            GROUP BY s.project_id,s.run_id,s.set_id,s.generation
        )
        UPDATE execution_entries e SET last_input_id=b.last_input_id
        FROM bounds b WHERE e.project_id=b.project_id AND e.run_id=b.run_id AND e.input_set_id=b.set_id;
        ALTER TABLE execution_entries ENABLE TRIGGER immutable_execution_entry;
        ALTER TABLE execution_entries DROP COLUMN input_set_id, ALTER COLUMN last_input_id SET NOT NULL,
            ADD CONSTRAINT writing_step_input FOREIGN KEY(project_id,run_id,last_input_id)
                REFERENCES writing_inputs(project_id,run_id,id);
        CREATE INDEX execution_entry_inputs ON execution_entries(project_id,run_id,last_input_id);
        ALTER TABLE writing_inputs DROP COLUMN generation;
        CREATE INDEX writing_source_uses ON writing_inputs(owner_project_id,resource_kind,identity);
        CREATE INDEX writing_source_bytes ON writing_inputs(owner_project_id,(binding->>'sha256'))
            WHERE resource_kind='blob';

        DROP TRIGGER runtime_reference_projection ON runtime_records;
        ALTER TABLE runtime_records DROP COLUMN execution_run_id, DROP COLUMN execution_input_set_id;
        CREATE TRIGGER runtime_reference_projection AFTER INSERT ON runtime_records
            FOR EACH ROW WHEN (NEW.reference_policy='legacy/1') EXECUTE FUNCTION project_runtime_references();
        ALTER TABLE runtime_records ADD CONSTRAINT acquisition_reference_contract CHECK (
            (reference_policy='legacy/1' AND reference_manifest IS NULL AND journal_binding IS NULL
                AND journal_fingerprint IS NULL)
            OR (reference_policy='acquisition-journal/2' AND record_kind='acquisition_record'
                AND audience='project' AND reference_manifest IS NOT NULL AND journal_binding IS NOT NULL
                AND jsonb_typeof(reference_manifest)='array' AND jsonb_typeof(journal_binding)='object'
                AND journal_fingerprint IS NOT NULL)
        );
        INSERT INTO execution_entry_denials(project_id,entry_id,event_id,reason)
        SELECT w.project_id,l.entry_id,w.event_id,w.reason
        FROM execution_record_withdrawals w JOIN semantic_execution_links l
          ON l.project_id=w.project_id AND l.runtime_record_id=w.record_id
        UNION ALL
        SELECT i.project_id,e.entry_id,w.event_id,w.reason
        FROM execution_record_withdrawals w JOIN writing_inputs i
          ON i.owner_project_id=w.project_id AND i.resource_kind='runtime' AND i.identity=w.record_id::text
        JOIN execution_entries e ON e.project_id=i.project_id AND e.run_id=i.run_id AND e.last_input_id>=i.id
        ON CONFLICT DO NOTHING;
        DROP TABLE execution_record_withdrawals;
        DROP VIEW execution_input_resources;
        DROP TABLE writing_bindings,execution_input_sets;
    """)


def downgrade():
    raise RuntimeError("Writing inputs no longer retain the old root history.")
