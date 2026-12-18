"""One blob-access decision for scalar storage checks and operation graph facts."""

from podgen.domain.errors import AccessDenied

BLOB_COLUMNS = """
b.project_id,b.storage_key,b.sha256,b.byte_length,b.media_type
""".strip()

BLOB_FACTS = f"""
SELECT {BLOB_COLUMNS} FROM blobs b WHERE project_id=:p AND storage_key=ANY(:keys)
"""


def validate_binding(reference, row):
    if row is None or (row["sha256"], row["byte_length"], row["media_type"]) != (
        reference.sha256,
        reference.byte_length,
        reference.media_type,
    ):
        raise AccessDenied()


class BlobFacts:
    """Exact byte bindings loaded by metadata frontier, with one access decision."""

    def __init__(self, repo, tx, role, *, publication=None):
        self.repo, self.tx, self.role, self.rows = repo, tx, role, {}
        self.publication = publication

    def pending(self, project, keys):
        keys = set(keys)
        if self.publication is not None:
            self.publication.sync()
        return [key for key in keys if (project, key) not in self.rows]

    def load(self, project, keys):
        from .database import query

        pending = self.pending(project, keys)
        for offset in range(0, len(pending), 64):
            for row in query(
                self.tx,
                BLOB_FACTS,
                p=project,
                keys=pending[offset : offset + 64],
            ).mappings():
                self.rows[row["project_id"], row["storage_key"]] = row

    def check(self, project, reference):
        self.load(project, [reference.storage_key])
        row = self.rows.get((project, reference.storage_key))
        validate_binding(reference, row)
