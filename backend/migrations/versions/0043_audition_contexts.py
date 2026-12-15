"""Keep show/draft audition membership separate from reusable paid results."""

from alembic import op

revision = "0043_audition_contexts"
down_revision = "0042_voice_catalog_samples"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE web_audition_contexts (
      project_id uuid NOT NULL, actor_id uuid NOT NULL, context_id uuid NOT NULL,
      audition_id uuid NOT NULL, created_at timestamptz NOT NULL,
      PRIMARY KEY(project_id,actor_id,context_id,audition_id),
      FOREIGN KEY(project_id,audition_id) REFERENCES web_auditions(project_id,audition_id));
      CREATE INDEX web_audition_context_history ON web_audition_contexts
        (project_id,actor_id,context_id,created_at DESC,audition_id DESC);""")


def downgrade():
    raise RuntimeError("Show audition membership must be retained")
