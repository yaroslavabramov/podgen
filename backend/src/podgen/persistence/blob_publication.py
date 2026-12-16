"""Publish verified bytes only after fresh authorization; no network inside SQL transactions."""

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError

from .batch_insert import insert_rows
from .blob_access import validate_identity
from .blob_registration import acquire_bindings
from .blob_registration import inspect_batch as _inspect_batch
from .database import one
from .media_integrity import register_media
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


def _register(tx, project, new, staged):
    if not new:
        return []
    rows = [dict(project_id=project, **ref.model_dump()) for ref in new.values()]
    blocks = {(x.sha256, x.media_type): x.block_hashes for x in staged if x.block_hashes is not None}
    if blocks:
        return register_media(tx, project, rows, [blocks.get(key) for key in new])
    return insert_rows(tx, "blobs", rows, on_conflict=True, returning=True)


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
    published = {}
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
                published[key] = repo.objects.publish(project, item)

    def acquire(tx):
        return acquire_bindings(repo, tx, project, published, staged, public_only=public_only)

    def scalar(tx):
        current = _inspect_batch(repo, tx, project, staged, public_only=public_only)
        new = {key: ref for key, ref in published.items() if key not in current}
        inserted = _register(tx, project, new, staged)
        winners = current | {
            (row["sha256"], row["media_type"]): BlobRef(
                **{key: row[key] for key in ("storage_key", "sha256", "byte_length", "media_type")}
            )
            for row in inserted
        }
        return commit(tx, winners)

    def commit(tx, winners):
        missing = [item for item in staged if (item.sha256, item.media_type) not in winners]
        if missing:
            # READ COMMITTED scalar writers can lose INSERT to a row committed
            # after the first inspection. This fresh, race-only lookup checks the
            # winner and current flags; RR receipt writers retry 40001 instead.
            winners.update(_inspect_batch(repo, tx, project, missing, public_only=public_only))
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
        refs = [winners[item.sha256, item.media_type] for item in staged]
        return publish(tx, refs) if publish is not None else refs

    for attempt in range(3):
        try:
            if publish is not None:
                return publish_with_refresh(repo, project, commit, acquire=acquire)
            with repo.database.transaction() as tx:
                return scalar(tx)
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
