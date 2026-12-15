"""Read and verify complete revisions for one bounded set of artifact references."""

from podgen.domain.errors import ContractError

from .access_facts import access_facts
from .database import query
from .read_authorization import read_connection


def read_many(repo, project_id, references):
    references = tuple(references)
    if len(references) > 64:
        raise ContractError("artifact_read_batch_too_large")
    if not references:
        return []
    with read_connection(repo) as tx:
        repo.authorize_project(tx, project_id)
        facts = access_facts(repo, tx)
        identities = {ref.revision_id for ref in references}
        facts.artifacts.expand(identities)
        facts.prefetch_runtime_links()
        for ref in dict.fromkeys(references):
            repo._authorize_artifact(tx, project_id, ref)
        rows = query(
            tx, "SELECT * FROM artifact_revisions WHERE revision_id=ANY(:ids)", ids=list(identities)
        ).mappings()
        revisions = {}
        for row in rows:
            repo._verify_hash(tx, row)
            revisions[row["revision_id"]] = repo._envelope(row)
        return [revisions[ref.revision_id] for ref in references]
