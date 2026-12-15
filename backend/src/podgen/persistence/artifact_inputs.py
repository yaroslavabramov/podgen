"""Unique immutable reads, with every field-dependent contract checked separately."""

from .database import query


class ArtifactInputs:
    """Only retain requested bodies after the batch authorized their dependency union."""

    def __init__(self, repo, tx, project, public_reader):
        self.repo, self.tx, self.project = repo, tx, project
        self.public_reader, self.rows = public_reader, {}

    def load(self, references):
        pending = list({ref.revision_id for ref in references if ref.revision_id not in self.rows})
        for offset in range(0, len(pending), 64):
            for row in query(
                self.tx,
                "SELECT * FROM artifact_revisions WHERE revision_id=ANY(:ids)",
                ids=pending[offset : offset + 64],
            ).mappings():
                self.rows[row["revision_id"]] = row

    def resolve(self, ref):
        # Binding validation may discover deeper immutable inputs. They are still
        # authorized here; only explicitly requested business bodies are retained.
        self.repo._authorize_artifact(self.tx, self.project, ref)
        if ref.revision_id not in self.rows:
            if self.public_reader is not None and self.public_reader is not self.repo:
                self.public_reader._authorize_artifact(self.tx, self.project, ref)
            self.load([ref])
        return self.rows[ref.revision_id]
