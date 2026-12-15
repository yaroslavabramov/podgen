"""Index changes to the dependency lists of existing revisions."""

from pathlib import Path

from alembic import op

revision = "0044_execution_dependencies"
down_revision = "0043_audition_contexts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    # Existing expansion versions remain valid for the older conservative reader.
    op.execute("""
        DROP TRIGGER mark_revalidated_inputs ON dependency_revalidations;
        DROP TRIGGER mark_revoked_inputs ON revocations;
        DROP FUNCTION mark_execution_dependencies();
        DROP INDEX dependency_revalidation_authority;
        DROP TABLE execution_dependency_changes;
    """)
