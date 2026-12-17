"""Keep only newly introduced roots at each immutable input generation."""

from hashlib import sha256
from itertools import groupby

import rfc8785
import sqlalchemy as sa
from alembic import op

revision = "0067_input_roots"
down_revision = "0066_journal_bytes"


def _digest(value):
    return sha256(rfc8785.dumps(value)).hexdigest()


def _convert(*, compact):
    # Read one run at a time. Preserve the original content identity, including
    # the distinction between evaluation and generation of the same reference.
    db = op.get_bind()
    op.execute("ALTER TABLE execution_input_sets DISABLE TRIGGER immutable_execution_inputs")
    rows = db.execute(
        sa.text("""
        SELECT project_id,run_id,set_id,identity,roots FROM execution_input_sets
        ORDER BY project_id,run_id,generation
    """).execution_options(yield_per=128)
    )
    with rows:
        for _, run in groupby(rows, lambda row: (row.project_id, row.run_id)):
            seen = {}
            for row in run:
                current = {_digest(root): root for root in row.roots}
                new = sorted(current.keys() - seen.keys())
                seen.update(current)
                complete = [seen[key] for key in sorted(seen)]
                if not new or _digest(complete) != row.identity:
                    raise ValueError("execution_input_history_mismatch")
                stored = [current[key] for key in new] if compact else complete
                if row.roots != stored:
                    db.execute(
                        sa.text("""
                        UPDATE execution_input_sets SET roots=CAST(:roots AS json)
                        WHERE project_id=:project AND set_id=:id
                    """),
                        dict(project=row.project_id, id=row.set_id, roots=rfc8785.dumps(stored).decode()),
                    )
    op.execute("ALTER TABLE execution_input_sets ENABLE TRIGGER immutable_execution_inputs")


def upgrade():
    op.execute("LOCK TABLE execution_input_sets IN ACCESS EXCLUSIVE MODE")
    op.execute("DROP TRIGGER execution_input_extension ON execution_input_sets")
    op.execute("DROP FUNCTION check_execution_input_extension()")
    _convert(compact=True)
    op.execute("""
        ALTER TABLE execution_input_sets
          ADD COLUMN predecessor bigint GENERATED ALWAYS AS (nullif(generation,0)-1) STORED,
          ADD CONSTRAINT input_predecessor FOREIGN KEY(project_id,run_id,predecessor)
            REFERENCES execution_input_sets(project_id,run_id,generation),
          ADD CONSTRAINT nonempty_roots CHECK(json_array_length(roots)>0);
        COMMENT ON COLUMN execution_input_sets.roots IS
          'Typed roots first introduced in this generation. Identity covers the whole prefix.'
    """)


def downgrade():
    op.execute("ALTER TABLE execution_input_sets DROP COLUMN predecessor, DROP CONSTRAINT nonempty_roots")
    op.execute("COMMENT ON COLUMN execution_input_sets.roots IS NULL")
    _convert(compact=False)
    op.execute("""
        CREATE FUNCTION check_execution_input_extension() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE previous execution_input_sets%ROWTYPE;
        BEGIN
          SELECT * INTO previous FROM execution_input_sets
          WHERE project_id=NEW.project_id AND run_id=NEW.run_id ORDER BY generation DESC LIMIT 1;
          IF FOUND THEN
            IF NEW.generation<>previous.generation+1 OR NOT(NEW.roots::jsonb @> previous.roots::jsonb) THEN
              RAISE EXCEPTION 'execution inputs must extend their exact predecessor';
            END IF;
          ELSIF NEW.generation<>0 THEN
            RAISE EXCEPTION 'execution inputs must start at generation zero';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER execution_input_extension BEFORE INSERT ON execution_input_sets
          FOR EACH ROW EXECUTE FUNCTION check_execution_input_extension()
    """)
