"""Force a repeatable-read retry on a competing insert during publication."""

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import BlobRef
from podgen.persistence import blob_publication
from podgen.persistence.database import query
from tests.support.artifact_publication import transaction_guard
from tests.support.blob_publication_postgres import stored_repo


@pytest.mark.parametrize("legacy_winner", [False, True])
def test_scalar_conflict_retries_only_registration_and_verifies_outside_sql(
    repo, scope, tmp_path, monkeypatch, request, legacy_winner
):
    actual, s3 = stored_repo(repo, tmp_path)
    project = scope[0]
    raw = b"SYNTHETIC deterministic post-inspection blob conflict"
    legacy = BlobRef(
        storage_key=f"{project}/{uuid4()}/legacy-conflict",
        sha256=hashlib.sha256(raw).hexdigest(),
        byte_length=len(raw),
        media_type="text/plain",
    )
    if legacy_winner:
        # Prepare the competing object before any victim SQL transaction starts.
        s3.legacy(legacy.storage_key, raw, legacy.media_type)
    transaction_guard(actual, monkeypatch, request.addfinalizer)
    inspected, verified = [], []
    inspect = blob_publication._inspect_batch
    verify = actual.objects.verify_existing

    def inspect_before_upload(repo, tx, project, staged, **options):
        value = inspect(repo, tx, project, staged, **options)
        inspected.append(tuple((item.sha256, item.media_type) for item in staged))
        return value

    def verify_winner(project, ref, staged):
        verified.append(ref)
        return verify(project, ref, staged)

    monkeypatch.setattr(blob_publication, "_inspect_batch", inspect_before_upload)
    monkeypatch.setattr(actual.objects, "verify_existing", verify_winner)
    with actual.objects.stage(project, io.BytesIO(raw), "text/plain") as staged:
        winner = legacy if legacy_winner else staged.reference(project)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with repo.database.transaction() as tx:
            query(
                tx,
                "INSERT INTO blobs VALUES(:p,:key,:sha,:length,:media)",
                p=project,
                key=winner.storage_key,
                sha=winner.sha256,
                length=winner.byte_length,
                media=winner.media_type,
            )
            pending = pool.submit(actual.save_blob, project, io.BytesIO(raw), "text/plain")
            # The new inspection and INSERT share a statement. Wait until the
            # competing INSERT actually blocks on our uncommitted unique key.
            deadline = monotonic() + 10
            while not query(
                tx,
                """SELECT 1 FROM pg_stat_activity
                WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid))""",
            ).first():
                assert monotonic() < deadline and not pending.done()
                # A newly connected publisher may be missing from the first statistics snapshot.
                query(tx, "SELECT pg_stat_clear_snapshot()")
                sleep(0.01)
        assert pending.result(timeout=10) == winner
    assert len(inspected) == 1
    assert verified == ([legacy] if legacy_winner else [])
    assert s3.counts["put"] == 1 and s3.counts["get"] == int(legacy_winner)
    with repo.database.read_transaction() as tx:
        assert query(tx, "SELECT count(*) FROM blobs WHERE project_id=:p", p=project).scalar_one() == 1
