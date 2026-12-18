"""Replace the evaluator role and audience with owner access to a private archive."""

from alembic import op

revision = "0077_private_audience"
down_revision = "0076_search_documents"


def upgrade():
    op.execute("""
        DROP VIEW protected_byte_hashes;

        UPDATE project_members SET role='owner' WHERE role='evaluator';
        ALTER TABLE project_members DROP CONSTRAINT project_members_role_check,
            ADD CONSTRAINT project_members_role_check CHECK (role IN ('owner','editor','viewer','operator'));

        ALTER TABLE artifact_revisions DISABLE TRIGGER USER;
        ALTER TABLE artifact_revisions DROP CONSTRAINT artifact_revisions_audience_check;
        UPDATE artifact_revisions SET audience='private' WHERE audience='evaluator';
        ALTER TABLE artifact_revisions ADD CONSTRAINT artifact_revisions_audience_check
            CHECK (audience IN ('project','private'));
        ALTER TABLE artifact_revisions ENABLE TRIGGER USER;

        ALTER TABLE runtime_records DISABLE TRIGGER USER;
        UPDATE runtime_records SET audience='private' WHERE audience='evaluator';
        ALTER TABLE runtime_records ENABLE TRIGGER USER;
    """)


def downgrade():
    raise RuntimeError("Restore the database backup from before 0077.")
