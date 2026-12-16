"""One audio publication SQL, even for short reads, mixed batches, retries and contention."""

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence import blob_publication
from podgen.persistence.database import one, query
from podgen.persistence.media_blocks import BLOCK_BYTES, verified_range
from podgen.persistence.media_integrity import cached_hashes, restore_hashes


class ShortReads(io.BytesIO):
    def read(self, n):
        return super().read(min(n, 4093))


def hashes(raw):
    return b"".join(
        hashlib.sha256(raw[i : i + BLOCK_BYTES]).digest() for i in range(0, len(raw), BLOCK_BYTES)
    )


def saved(repo, project):
    with repo.database.read_transaction() as tx:
        return {
            row["storage_key"]: row["hashes"]
            for row in query(
                tx, "SELECT storage_key,hashes FROM media_block_hashes WHERE project_id=:p", p=project
            ).mappings()
        }


def test_mixed_publication_commits_audio_only_in_the_original_sql(repo, scope):
    p, _ = scope
    raw = b"x" * BLOCK_BYTES + b"y" * BLOCK_BYTES + b"end"
    statements = []

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    with (
        repo.objects.stage(p, ShortReads(raw), "audio/wav") as voice,
        repo.objects.stage(p, io.BytesIO(raw), "application/octet-stream") as other,
        repo.objects.stage(p, ShortReads(b""), "audio/mpeg") as empty,
    ):
        batch = [voice, other, voice, empty]
        event.listen(repo.database.engine, "before_cursor_execute", count)
        try:
            a, b, repeated, c = blob_publication.publish_staged(repo, p, batch)
        finally:
            event.remove(repo.database.engine, "before_cursor_execute", count)
        assert a == repeated and a != b
        assert len(statements) == 3
        assert "INSERT INTO blobs" in statements[-1] and "INSERT INTO media_block_hashes" in statements[-1]
        assert blob_publication.publish_staged(repo, p, batch) == [a, b, a, c]
    assert saved(repo, p) == {a.storage_key: hashes(raw), c.storage_key: b""}
    with repo.objects.open_range(p, a, BLOCK_BYTES - 4, BLOCK_BYTES + 8) as span:
        assert span.read() == b"x" * 4 + b"y" * 8 and not span.read(1)
    for start, stop in ((1, 3), (BLOCK_BYTES - 8, BLOCK_BYTES + 9), (0, len(raw))):
        data = b"".join(verified_range(repo.objects, p, a, hashes(raw), start, stop))
        assert data == raw[start:stop]
    # Reading a small, unmodified piece of a corrupted block must still fail.
    repo.objects._path(p, a.storage_key).write_bytes(b"!" + raw[1:])
    with pytest.raises(ContractError, match="blob_integrity_error"):
        next(verified_range(repo.objects, p, a, hashes(raw), 1, 3))


def test_only_the_committed_audio_winner_publishes_checksums(repo, scope, monkeypatch):
    p, _ = scope
    raw = b"sample"
    rendezvous, register = Barrier(2), blob_publication.register_media

    def together(*args):
        rendezvous.wait(10)
        return register(*args)

    def submit(_):
        return repo.save_blob(p, io.BytesIO(raw), "audio/wav")

    monkeypatch.setattr(blob_publication, "register_media", together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(submit, range(2))
    assert a == b and saved(repo, p) == {a.storage_key: hashes(raw)}
    monkeypatch.setattr(blob_publication, "register_media", register)

    def reject(tx, refs):
        assert one(tx, "SELECT 1 FROM media_block_hashes WHERE storage_key=:k", k=refs[0].storage_key)
        raise AccessDenied()

    with (
        repo.objects.stage(p, io.BytesIO(b"not released"), "audio/wav") as candidate,
        pytest.raises(AccessDenied),
    ):
        blob_publication.publish_staged(repo, p, [candidate], publish=reject)
    assert saved(repo, p) == {a.storage_key: hashes(raw)}


def test_legacy_checksums_require_verified_bytes_and_live_access_once(repo, scope, monkeypatch):
    p, _ = scope
    raw = b"old recording"
    ref = repo.objects.put(p, io.BytesIO(raw), "audio/wav")
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO blobs VALUES(:p,:storage_key,:sha256,:byte_length,:media_type)",
            p=p,
            **ref.model_dump(),
        )
    path = repo.objects._path(p, ref.storage_key)
    path.write_bytes(b"!" + raw[1:])
    with pytest.raises(ContractError, match="blob_integrity_error"):
        restore_hashes(repo, p, ref, reauthorize=lambda: None)
    path.write_bytes(raw)

    checks = []

    def revoked():
        checks.append(True)
        if len(checks) == 2:
            raise AccessDenied()

    with pytest.raises(AccessDenied):
        restore_hashes(repo, p, ref, reauthorize=revoked)
    assert saved(repo, p) == {}
    gate, read, calls = Barrier(3), repo.objects.iter_read, []

    def download(*args):
        calls.append(True)
        yield from read(*args)

    def load(_):
        assert cached_hashes(repo, p, ref) is None
        gate.wait(timeout=10)
        return restore_hashes(repo, p, ref, reauthorize=lambda: None)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=3) as pool:
        patch.setattr(repo.objects, "iter_read", download)
        assert list(pool.map(load, range(3))) == [hashes(raw)] * 3
    assert len(calls) == 1
    monkeypatch.setattr(repo.objects, "iter_read", lambda *_: pytest.fail("repeated full download"))
    assert cached_hashes(repo, p, ref) == hashes(raw)
    assert saved(repo, p) == {ref.storage_key: hashes(raw)}
