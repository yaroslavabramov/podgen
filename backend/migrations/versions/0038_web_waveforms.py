"""Immutable, content-bound waveform derivatives; authorization remains live."""

from alembic import op

revision = "0038_web_waveforms"
down_revision = "0037_web_interface"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE web_audio_waveforms (
      project_id uuid NOT NULL REFERENCES projects(project_id), audio_sha256 text NOT NULL,
      algorithm text NOT NULL, payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(project_id,audio_sha256,algorithm));
    CREATE TRIGGER immutable_web_audio_waveform BEFORE UPDATE OR DELETE ON web_audio_waveforms
      FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();""")


def downgrade():
    op.execute("DROP TABLE web_audio_waveforms")
