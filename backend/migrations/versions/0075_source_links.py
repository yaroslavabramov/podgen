"""Publish acquisition links with the other document relations."""

from alembic import op

revision = "0075_source_links"
down_revision = "0074_writing_inputs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DROP TRIGGER acquisition_reference_projection ON runtime_records;
        DROP FUNCTION project_acquisition_references();
        ALTER TABLE runtime_records DROP COLUMN reference_manifest, DROP COLUMN journal_fingerprint;
        ALTER TABLE runtime_records ADD CONSTRAINT acquisition_reference_contract CHECK (
            (reference_policy='legacy/1' AND journal_binding IS NULL)
            OR (reference_policy='acquisition-journal/2' AND record_kind='acquisition_record'
                AND audience='project' AND journal_binding IS NOT NULL
                AND jsonb_typeof(journal_binding)='object')
        );
    """)


def downgrade():
    raise RuntimeError("Restoring the former acquisition writer requires its reference manifests.")
