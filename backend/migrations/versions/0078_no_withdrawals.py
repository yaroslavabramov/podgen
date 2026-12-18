"""Remove source withdrawals: access follows project roles and private archives."""

from alembic import op

revision = "0078_no_withdrawals"
down_revision = "0077_private_audience"


def upgrade():
    op.execute("""
        DROP TRIGGER IF EXISTS reusable_source_search_access ON source_search_documents;
        DROP TRIGGER IF EXISTS reusable_source_search_access ON source_search_scope_dependencies;
        DROP TRIGGER IF EXISTS reusable_source_search_withdrawal ON blob_access_revocations;
        DROP FUNCTION IF EXISTS reject_withdrawn_reusable_search();
        DROP FUNCTION IF EXISTS revoke_reusable_source_search();
        DROP TABLE blob_access_revocations;
        DROP TABLE execution_entry_denials;
        DROP TABLE invalidations;
    """)


def downgrade():
    raise RuntimeError("Restore the database backup from before 0078.")
