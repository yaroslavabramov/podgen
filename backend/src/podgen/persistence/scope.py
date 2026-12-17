"""Live namespace, audience, catalog and privacy checks for every read."""

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.project_access import require_evaluation

from .artifact_policy import CONFIG_KINDS, HIDDEN_KINDS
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

    def publication(self, tx, consumer_project, row):
        if row["kind"] not in CONFIG_KINDS:
            raise AccessDenied()
        namespace = one(tx, "SELECT namespace_kind FROM projects WHERE project_id=:p", p=row["project_id"])
        if namespace["namespace_kind"] != "catalog":
            raise AccessDenied()
        publication = one(
            tx,
            """SELECT p.* FROM catalog_publications p WHERE p.project_id=:p AND p.revision_id=:r
                               AND NOT EXISTS(SELECT 1 FROM catalog_revocations v WHERE v.publication_id=p.publication_id)""",
            p=row["project_id"],
            r=row["revision_id"],
        )
        if (
            publication is None
            or str(consumer_project) not in publication["config"]["allowed_consumer_project_ids"]
        ):
            raise AccessDenied()
        if (
            row["kind"] == "VoiceProfile"
            and (row["catalog_voice_kind"] if "catalog_voice_kind" in row else row["payload"]["voice_kind"])
            != "stock"
        ):
            raise AccessDenied()
        return publication

    def resolve(self, tx, project_id, ref):
        from .access_facts import access_facts

        self.repo.authorize_project(tx, project_id)
        facts = access_facts(self.repo, tx)
        row = facts.artifacts.row(ref)
        if row is None:
            raise AccessDenied()
        if row["project_id"] != project_id:
            self.repo._publication(tx, project_id, row)
        if row["audience"] == "evaluator" or row["kind"] in HIDDEN_KINDS:
            require_evaluation(self.repo, tx, row["project_id"])
        facts.artifacts.expand([ref.revision_id])
        facts.prefetch_runtime_links()
        for blob in facts.artifacts.bindings[row["revision_id"]]:
            facts.blobs.check(row["project_id"], blob)
        for child in row["input_refs"]:
            self.repo._authorize_artifact(tx, project_id, child)
        for link in row["runtimes"]:
            self.repo._runtime(tx, row["project_id"], link)
        return row

    def runtime(self, tx, project_id, ref):
        self.repo.authorize_project(tx, project_id)
        from .access_facts import access_facts

        facts = access_facts(self.repo, tx)
        row = facts.runtimes.row(project_id, ref)
        facts.prefetch_runtime_links()
        if row is None:
            raise AccessDenied()
        if row["audience"] == "evaluator":
            require_evaluation(self.repo, tx, project_id)
        from .private_journal.semantic_access import authorize_closure

        authorize_closure(self.repo, facts.runtimes, project_id, [ref])
        references = facts.runtimes.references[project_id, ref.record_id]
        for linked in references:
            if isinstance(linked, ArtifactRef):
                if (project_id, linked) not in facts.runtimes.bound_artifacts:
                    self.repo._authorize_artifact(tx, project_id, linked)
            elif isinstance(linked, RuntimeRef):
                self.repo._runtime(tx, project_id, linked)
            else:
                facts.blobs.check(project_id, linked)
        return {key: row[key] for key in ("project_id", "record_id", "record_kind", "audience")}
