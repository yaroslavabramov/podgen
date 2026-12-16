"""Keep one content-addressed index. All removed rows are rebuildable search projections."""

from alembic import op

revision = "0065_document_index"
down_revision = "0064_master_waveform"


def upgrade():
    op.execute("""
        DROP TRIGGER source_search_withdrawal ON blob_access_revocations;
        DROP FUNCTION revoke_source_search_projection();
        DROP TABLE source_search_dependencies,source_search_builds,source_search_chunks,source_search_indexes;
        DROP FUNCTION reject_withdrawn_search_projection();

        DELETE FROM source_search_documents d USING source_search_document_chunks c
            WHERE c.project_id=d.project_id AND c.document_key=d.document_key AND c.passage_sha256 IS NULL;
        ALTER TABLE source_search_document_chunks ALTER COLUMN passage_sha256 SET NOT NULL;
    """)


def downgrade():
    raise RuntimeError("Restore the pre-0065 backup.")
