"""Durable, actor-owned show auditions and exact prepared configurations."""

from alembic import op

revision = "0041_show_auditions"
down_revision = "0040_batched_input_bindings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE web_auditions (
      project_id uuid NOT NULL REFERENCES projects(project_id), actor_id uuid NOT NULL,
      audition_id uuid NOT NULL, fingerprint text NOT NULL, settings_hash text NOT NULL,
      request jsonb NOT NULL, prepared jsonb NOT NULL,
      status text NOT NULL DEFAULT 'prepared' CHECK(status IN ('prepared','queued','running','completed','failed','interrupted')),
      result jsonb, error_code text, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,audition_id), UNIQUE(project_id,actor_id,fingerprint));
      CREATE INDEX web_auditions_owner ON web_auditions(project_id,actor_id,created_at DESC,audition_id DESC);
      CREATE INDEX web_auditions_queue ON web_auditions(project_id,actor_id,created_at) WHERE status='queued';""")


def downgrade():
    raise RuntimeError("Audition receipts must be retained")
