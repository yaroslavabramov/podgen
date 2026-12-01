"""Seed only completed immutable document computation, never run memberships or grants."""

from uuid import UUID

from sqlalchemy import create_engine, text


def seed(source_url, target_url, project):
    source, target = create_engine(source_url), create_engine(target_url)
    try:
        with source.connect() as src, target.begin() as dst:
            dst.execute(
                text("CREATE TEMP TABLE cached_documents (LIKE source_search_documents) ON COMMIT DROP")
            )
            dst.execute(
                text("CREATE TEMP TABLE cached_chunks (LIKE source_search_document_chunks) ON COMMIT DROP")
            )
            for table, select in (
                (
                    "cached_documents",
                    "SELECT * FROM source_search_documents WHERE project_id=%s AND completed",
                ),
                (
                    "cached_chunks",
                    "SELECT c.* FROM source_search_document_chunks c JOIN source_search_documents d "
                    "USING(project_id,document_key) WHERE c.project_id=%s AND d.completed",
                ),
            ):
                with src.connection.driver_connection.cursor() as reader:
                    with dst.connection.driver_connection.cursor() as writer:
                        with reader.copy(
                            "COPY (" + select + ") TO STDOUT (FORMAT BINARY)", (UUID(project),)
                        ) as output:
                            with writer.copy(f"COPY {table} FROM STDIN (FORMAT BINARY)") as incoming:
                                for block in output:
                                    incoming.write(block)
            conflict = dst.execute(
                text("""SELECT EXISTS(
                SELECT 1 FROM source_search_documents d JOIN cached_documents c USING(project_id,document_key)
                WHERE (d.source_sha256,d.source_length,d.profile_sha256,d.profile,d.language)
                    IS DISTINCT FROM (c.source_sha256,c.source_length,c.profile_sha256,c.profile,c.language))
                OR EXISTS(SELECT 1 FROM source_search_document_chunks d JOIN cached_chunks c
                    USING(project_id,document_key,start_offset,end_offset)
                    WHERE to_jsonb(d) IS DISTINCT FROM to_jsonb(c))""")
            ).scalar_one()
            if conflict:
                raise RuntimeError("cached_document_computation_conflict")
            dst.execute(
                text("""INSERT INTO source_search_documents SELECT * FROM cached_documents
                ON CONFLICT(project_id,document_key) DO UPDATE
                SET cursor_position=EXCLUDED.cursor_position,chunk_count=EXCLUDED.chunk_count,
                    completed=EXCLUDED.completed""")
            )
            dst.execute(
                text(
                    "INSERT INTO source_search_document_chunks SELECT * FROM cached_chunks ON CONFLICT DO NOTHING"
                )
            )
            mismatch = dst.execute(
                text("""SELECT EXISTS(SELECT 1 FROM cached_documents d
                WHERE d.chunk_count<>(SELECT count(*) FROM source_search_document_chunks c
                    WHERE c.project_id=d.project_id AND c.document_key=d.document_key))""")
            ).scalar_one()
            if mismatch:
                raise RuntimeError("cached_document_chunk_count_mismatch")
    finally:
        source.dispose()
        target.dispose()
