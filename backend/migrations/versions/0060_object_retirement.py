"""Fence orphan cleanup against late catalog inserts for the same S3 version."""

from alembic import op

revision = "0060_object_retirement"
down_revision = "0059_procrastinate"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE retired_object_versions (
            project_id uuid NOT NULL REFERENCES projects(project_id),
            storage_key text NOT NULL,
            version_id text NOT NULL,
            retired_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (project_id, storage_key, version_id)
        )
    """)


def downgrade():
    # Stop both the collector and writers before rolling back.
    op.drop_table("retired_object_versions")
