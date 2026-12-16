"""Support liability monitoring without revisiting settled dispatch history."""

from alembic import op

revision = "0053_unsettled_dispatches"
down_revision = "0052_spend_control"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE INDEX web_unsettled_dispatches ON web_provider_dispatches(created_at)
        WHERE amount_usd IS NULL
    """)


def downgrade():
    op.execute("DROP INDEX web_unsettled_dispatches")
