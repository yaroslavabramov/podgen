"""Store writing steps directly. Retain the immutable request and response archive."""

from alembic import op

revision = "0069_direct_steps"
down_revision = "0068_native_intents"


def upgrade():
    op.execute("DROP TRIGGER execution_current_state ON execution_entries")
    op.execute("DROP FUNCTION maintain_execution_state()")
    op.execute("DROP FUNCTION project_execution_state(uuid,uuid,uuid,uuid,integer,uuid,bigint,json)")
    op.execute("DROP TABLE execution_heads, execution_state_inputs")
    op.execute("""
        CREATE TABLE writing_usage (
            project_id uuid NOT NULL, run_id uuid NOT NULL, operation_id uuid NOT NULL,
            amounts jsonb NOT NULL,
            PRIMARY KEY (project_id, run_id, operation_id),
            FOREIGN KEY (project_id,run_id) REFERENCES evaluation_writing_runs(project_id,run_id)
        )
    """)
    op.execute("""
        INSERT INTO writing_usage
        SELECT DISTINCT ON (project_id,run_id,op) project_id,run_id,op,change->'new'
        FROM execution_entries
        CROSS JOIN LATERAL jsonb_array_elements(charge_changes) change
        CROSS JOIN LATERAL (SELECT (change->>'operation_id')::uuid AS op) k
        ORDER BY project_id,run_id,op,revision DESC
    """)
    op.execute("""
        ALTER TABLE execution_entries DROP COLUMN commit_key, DROP COLUMN content_hash,
            DROP COLUMN charge_operations, DROP COLUMN charge_changes,
            DROP COLUMN observation_no, DROP COLUMN object_origins, DROP COLUMN data
    """)
    op.execute("""
        CREATE UNIQUE INDEX writing_dispatch_once ON execution_entries
        (project_id,run_id,operation_id)
        WHERE checkpoint_kind IN ('submit_intent','count_receipt_submit_intent',
                                  'count_intent','count_receipt_count_intent','tool_intent')
    """)
    op.execute("""
        CREATE UNIQUE INDEX writing_attempt_slot ON execution_attempt_states
        (project_id,run_id,stage,((descriptor->>'attempt_index')::integer))
    """)


def downgrade():
    raise NotImplementedError("Restore the previous application and database backup together")
