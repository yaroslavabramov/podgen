"""Store a writing record once, with its own identity and private file references."""

from alembic import op

revision = "0072_writing_records"
down_revision = "0071_run_inputs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DROP VIEW protected_byte_hashes;
        DROP TABLE evaluator_blob_classifications;
        DROP FUNCTION reserve_evaluator_protected_hash();
        DROP TABLE evaluator_protected_hashes;

        CREATE VIEW protected_byte_hashes AS
            SELECT b.project_id,b.sha256
            FROM runtime_blob_refs b JOIN runtime_records r USING(project_id,record_id)
            WHERE b.is_owned AND r.audience='evaluator'
            UNION ALL
            SELECT b.project_id,b.sha256
            FROM artifact_blobs a JOIN artifact_revisions r USING(project_id,revision_id)
            JOIN blobs b USING(project_id,storage_key) WHERE r.audience='evaluator';

        CREATE TABLE writing_records (
            project_id uuid NOT NULL,
            record_id uuid NOT NULL,
            record_kind text NOT NULL,
            entry_id uuid NOT NULL,
            position integer NOT NULL,
            event_kind text,
            source_turn_index integer,
            payload json NOT NULL,
            file_keys text[] NOT NULL DEFAULT '{}',
            PRIMARY KEY (project_id,record_id),
            UNIQUE (project_id,entry_id,position),
            FOREIGN KEY (project_id,entry_id) REFERENCES execution_entries DEFERRABLE INITIALLY DEFERRED
        );
        INSERT INTO writing_records
        SELECT e.project_id,(v->>'record_id')::uuid,v->>'record_kind',e.entry_id,n-1,
               v->'event'->>'kind',(v->'event'->>'source_turn_index')::integer,
               body,
               ARRAY(SELECT value->>'storage_key' FROM jsonb_each(e.owned_objects)
                     WHERE strpos((body)::text,value->>'storage_key')>0)
        FROM execution_entries e, ROWS FROM(jsonb_array_elements(e.archive_views),json_array_elements(e.archive_payloads)) WITH ORDINALITY records(v,body,n);

        ALTER TABLE execution_entries
            DROP COLUMN archive_ids, DROP COLUMN archive_views, DROP COLUMN archive_payloads,
            DROP COLUMN projection_version, DROP COLUMN owned_objects,
            DROP COLUMN owned_hashes, DROP COLUMN parent_entries;
        DROP INDEX execution_object_sha;
    """)


def downgrade():
    raise RuntimeError("The removed privacy graph cannot be reconstructed.")
