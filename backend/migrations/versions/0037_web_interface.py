"""Versioned shows and durable local UI commands, separate from production state."""

from alembic import op

revision = "0037_web_interface"
down_revision = "0036_current_execution_state"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE web_shows (
      project_id uuid NOT NULL REFERENCES projects(project_id), show_id uuid NOT NULL,
      actor_id uuid NOT NULL, revision integer NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,show_id));
    CREATE TABLE web_show_revisions (
      project_id uuid NOT NULL, show_id uuid NOT NULL, revision integer NOT NULL,
      payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,show_id,revision),
      FOREIGN KEY(project_id,show_id) REFERENCES web_shows(project_id,show_id));
    CREATE TRIGGER immutable_web_show_revision BEFORE UPDATE OR DELETE ON web_show_revisions
      FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();
    CREATE TABLE web_episodes (
      project_id uuid NOT NULL REFERENCES projects(project_id), run_id uuid NOT NULL,
      actor_id uuid NOT NULL, show_id uuid NOT NULL, show_revision integer NOT NULL,
      archived boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,run_id), FOREIGN KEY(project_id,show_id,show_revision)
      REFERENCES web_show_revisions(project_id,show_id,revision));
    CREATE TABLE web_commands (
      project_id uuid NOT NULL, command_id uuid NOT NULL, actor_id uuid NOT NULL,
      run_id uuid NOT NULL, operation text NOT NULL, payload jsonb NOT NULL, fingerprint text NOT NULL,
      status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','running','succeeded','failed','interrupted')),
      error_code text, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
      PRIMARY KEY(project_id,command_id));
    CREATE UNIQUE INDEX web_one_active_command ON web_commands(project_id,run_id)
      WHERE status IN ('queued','running');
    CREATE INDEX web_command_latest ON web_commands(project_id,run_id,actor_id,created_at DESC,command_id DESC);
    CREATE INDEX web_command_queue ON web_commands(project_id,actor_id,created_at)
      WHERE status='queued';
    CREATE INDEX web_episode_library ON web_episodes(project_id,actor_id,created_at DESC);
    CREATE INDEX web_show_library ON web_shows(project_id,actor_id,updated_at DESC);
    CREATE INDEX web_production_library ON episode_production_runs(project_id,actor_id,created_at DESC,run_id DESC);
    """)


def downgrade():
    raise RuntimeError("Retain show revisions and command receipts; roll back application code explicitly")
