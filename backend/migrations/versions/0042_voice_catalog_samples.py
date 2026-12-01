"""Immutable shared voice samples, independent of personal auditions."""

from alembic import op

revision = "0042_voice_catalog_samples"
down_revision = "0041_show_auditions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE web_voice_samples (
      project_id uuid NOT NULL REFERENCES projects(project_id), sample_key text NOT NULL,
      voice_id text NOT NULL, audio_run_id uuid NOT NULL, result_ref jsonb NOT NULL,
      audio_blob jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,sample_key));
      CREATE TRIGGER immutable_web_voice_sample BEFORE UPDATE OR DELETE ON web_voice_samples
      FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();""")


def downgrade():
    raise RuntimeError("Published samples and paid receipts must be retained")
