"""Use run-local source labels directly when querying reusable document vectors."""

from alembic import op

revision = "0076_search_documents"
down_revision = "0075_source_links"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE OR REPLACE FUNCTION revoke_reusable_source_search() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM project_id FROM projects WHERE project_id=NEW.project_id FOR UPDATE;
            DELETE FROM source_search_documents
            WHERE project_id=NEW.project_id AND source_sha256=NEW.sha256;
            DELETE FROM source_search_results r USING source_search_scope_dependencies s
            WHERE s.project_id=NEW.project_id AND s.sha256=NEW.sha256
                AND r.project_id=s.project_id AND r.shared_input_record_id=s.shared_input_record_id;
            RETURN NEW;
        END $$;
        DROP TABLE source_search_memberships;
    """)


def downgrade():
    raise RuntimeError("Source labels belong to the admitted documents.")
