"""Keep private model wire bytes and their checkpoint in the same database commit."""

import json
import os

import sqlalchemy as sa
from alembic import op

revision = "0066_journal_bytes"
down_revision = "0065_document_index"


def _copy(connection):
    from podgen.domain.contracts.common import BlobRef
    from podgen.web.storage import open_store, parse_storage

    location = os.environ.get("PODGEN_JOURNAL_SOURCE")
    if not location:
        raise RuntimeError("Set PODGEN_JOURNAL_SOURCE to the existing object directory or S3 configuration")
    source = json.loads(location) if location.lstrip().startswith("{") else location
    store = open_store(parse_storage(source, hosted=False))
    try:
        rows = sa.text("""
            SELECT project_id,storage_key,media_type,byte_length,sha256 FROM execution_objects
        """).execution_options(yield_per=256)
        with connection.execute(rows) as result:
            for row in result.mappings():
                project = row["project_id"]
                ref = BlobRef(**{key: row[key] for key in BlobRef.model_fields})
                body = store.read(project, ref)
                connection.execute(
                    sa.text("""UPDATE execution_objects SET body=:body
                        WHERE project_id=:project AND storage_key=:key"""),
                    dict(body=body, project=project, key=ref.storage_key),
                )
    finally:
        store.close()


def upgrade():
    connection = op.get_bind()
    op.execute("ALTER TABLE execution_objects ADD COLUMN body bytea")
    if connection.scalar(sa.text("SELECT EXISTS (SELECT FROM execution_objects)")):
        op.execute("ALTER TABLE execution_objects DISABLE TRIGGER immutable_execution_object")
        _copy(connection)
        op.execute("ALTER TABLE execution_objects ENABLE TRIGGER immutable_execution_object")
    op.execute("""
        ALTER TABLE execution_objects ALTER COLUMN body SET NOT NULL,
          ADD CONSTRAINT execution_body_integrity CHECK (
            octet_length(body)=byte_length AND encode(sha256(body),'hex')=sha256
          )
    """)


def downgrade():
    raise RuntimeError("Restore the database and object backup from before 0066.")
