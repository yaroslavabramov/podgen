"""Assembly and repair publish waveform metadata directly with the master."""

from alembic import op

revision = "0064_master_waveform"
down_revision = "0063_delivery_scope"


def upgrade():
    op.drop_table("web_audio_waveforms")


def downgrade():
    raise RuntimeError("Restore the pre-0064 backup.")
