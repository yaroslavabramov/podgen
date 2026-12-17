"""Use native provider intents alone and stop emitting unconsumed events."""

from alembic import op

revision = "0068_native_intents"
down_revision = "0067_input_roots"


def upgrade():
    op.execute("DROP TABLE web_generation_requests, outbox")


def downgrade():
    raise NotImplementedError("Discarded dispatch counters and events cannot be reconstructed")
