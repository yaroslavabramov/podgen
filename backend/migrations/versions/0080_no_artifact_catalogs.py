"""Drop tables of the unused canonical artifact model: acceptance, branches, packages and catalogs."""

from alembic import op

revision = "0080_no_artifact_catalogs"
down_revision = "0079_no_search_dependencies"


def upgrade():
    op.execute("""
        DROP TABLE revocations, acceptance_records, integration_events, branch_heads,
            mutation_receipts, task_input_heads, operational_records,
            catalog_references, catalog_revocations, catalog_publications;
        ALTER TABLE writing_inputs DROP CONSTRAINT writing_inputs_resource_kind_check,
            ADD CONSTRAINT writing_inputs_resource_kind_check
            CHECK (resource_kind IN ('artifact','runtime','blob'));
        ALTER TABLE projects DROP CONSTRAINT projects_namespace_kind_check,
            ADD CONSTRAINT projects_namespace_kind_check CHECK (namespace_kind = 'tenant');
    """)


def downgrade():
    raise RuntimeError("Restore the database backup from before 0080.")
