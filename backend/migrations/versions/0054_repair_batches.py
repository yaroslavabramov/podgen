"""Find previous orders for the exact recording under repair."""

from alembic import op

revision = "0054_repair_batches"
down_revision = "0053_unsettled_dispatches"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE INDEX web_repair_master ON web_spend_admissions
            (project_id, (terms #>> '{repair,master}'))
        WHERE operation='repair'
    """)


def downgrade():
    op.execute("DROP INDEX web_repair_master")
