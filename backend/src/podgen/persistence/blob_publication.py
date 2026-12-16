"""Publish verified bytes only after fresh authorization; no network inside SQL transactions."""

from podgen.domain.errors import ContractError

from .blob_access import validate_identity
from .blob_registration import acquire_bindings
from .blob_registration import inspect_batch as _inspect_batch
from .database import one
from .object_versions import publish_object
from .read_authorization import object_io


def check_identity(repo, tx, project_id, sha256, *, public_only=False):
    facts = one(
        tx,
        """SELECT
        EXISTS(SELECT 1 FROM protected_byte_hashes WHERE project_id=:p AND sha256=:sha) AS evaluator_only,
        EXISTS(SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=:sha) AS access_revoked""",
        p=project_id,
        sha=sha256,
    )
    role = (
        repo.authorize_project(tx, project_id)
        if facts["evaluator_only"] and not public_only and repo.purpose == "evaluation"
        else None
    )
    validate_identity(**dict(facts), purpose=repo.purpose, role=role, public_only=public_only)


def save_blob(repo, project_id, stream, media_type, **kwargs):
    with repo.database.transaction() as tx:
        repo.authorize_project(tx, project_id, write=True)
    with repo.objects.stage(project_id, stream, media_type, **kwargs) as staged:
        return publish_staged(repo, project_id, [staged])[0]


def publish_staged(repo, project, staged, *, publish=None, public_only=False):
    """One storage policy; optionally commit a receipt with its blob bindings.

    The callback is SQL-only. A legacy-key winner is verified outside the rolled
    back transaction before either its binding or receipt can be returned.
    """
    from .execution.inputs import publish_with_refresh

    if not staged or len(staged) > 64:
        raise ContractError("invalid_blob_publication_size")
    with repo.database.transaction() as tx:
        existing = _inspect_batch(repo, tx, project, staged, public_only=public_only)
    published, versions = {}, {}
    with object_io(repo):
        for item in staged:
            key = item.sha256, item.media_type
            if key in published:
                item.matches(published[key])
            elif key in existing:
                item.matches(existing[key])
                repo.objects.verify_existing(project, existing[key], item)
                published[key] = existing[key]
            else:
                published[key] = publish_object(repo.objects, project, item, versions)

    def acquire(tx):
        return acquire_bindings(
            repo, tx, project, published, staged, versions=versions, public_only=public_only
        )

    def verify(winners):
        if any((item.sha256, item.media_type) not in winners for item in staged):
            raise ContractError("blob_publication_missing")
        changed = []
        for item in staged:
            winner = winners[item.sha256, item.media_type]
            item.matches(winner)
            if winner != published[item.sha256, item.media_type]:
                changed.append((item, winner))
        if changed:
            raise _UnverifiedWinners(changed)
        return [winners[item.sha256, item.media_type] for item in staged]

    def commit(tx, registration):
        from .access_facts import access_facts

        winners, rows = registration
        refs = verify(winners)
        if publish is None:
            return refs
        # Only the final locked check belongs to this publication snapshot.
        # Readers still validate each exact binding, audience and purpose.
        facts = access_facts(repo, tx)
        for row in rows:
            facts.blobs.rows[project, row["storage_key"]] = dict(row, project_id=project)
        return publish(tx, refs)

    for attempt in range(3):
        try:
            if publish is not None or published.keys() != existing.keys():
                return publish_with_refresh(repo, project, commit, acquire=acquire)
            with repo.database.transaction() as tx:
                return verify(_inspect_batch(repo, tx, project, staged, public_only=public_only))
        except _UnverifiedWinners as error:
            with object_io(repo):
                for item, winner in error.changed:
                    repo.objects.verify_existing(project, winner, item)
                    published[item.sha256, item.media_type] = winner
            if attempt == 2:
                raise ContractError("blob_publication_unstable") from None


class _UnverifiedWinners(Exception):
    def __init__(self, changed):
        self.changed = changed
