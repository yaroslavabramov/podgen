"""Project and audience checks for one record; references are checked when they are read."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.project_access import require_private

from .database import one


class ScopeAccess:
    def __init__(self, repository):
        self.repo = repository

    def row(self, tx, ref):
        # Full rows are explicit business reads; never retain their payload in
        # the authorization facts or successful-node memo.
        return one(
            tx,
            "SELECT * FROM artifact_revisions WHERE revision_id=:r AND artifact_id=:a AND kind=:k",
            r=ref.revision_id,
            a=ref.artifact_id,
            k=ref.kind,
        )

    def resolve(self, tx, project_id, ref):
        from .access_facts import access_facts

        self.repo.authorize_project(tx, project_id)
        facts = access_facts(self.repo, tx)
        row = facts.artifacts.row(ref)
        if row is None:
            raise AccessDenied()
        if row["project_id"] != project_id:
            raise AccessDenied()
        if row["audience"] == "private":
            require_private(self.repo, tx, row["project_id"])
        return row

    def runtime(self, tx, project_id, ref):
        self.repo.authorize_project(tx, project_id)
        from .access_facts import access_facts

        facts = access_facts(self.repo, tx)
        row = facts.runtimes.row(project_id, ref)
        if row is None:
            raise AccessDenied()
        if row["audience"] == "private":
            require_private(self.repo, tx, project_id)
        return {key: row[key] for key in ("project_id", "record_id", "record_kind", "audience")}
