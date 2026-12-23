"""Content-addressed Unicode ranges remain bounded and reauthorize even cached bytes."""

import io
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.source_reading import read_sources
from podgen.persistence.text_source import verified_text
from podgen.runtime.editorial.journal import WritingJournal


def test_large_unicode_stream_never_reads_whole_blob_and_cached_ranges_recheck_access(
    repo, scope, monkeypatch
):
    text = "Ёжик 🚀 exact original.\r\n" * 100000
    blob = repo.save_blob(scope[0], io.BytesIO(text.encode()), "text/plain; charset=utf-8")
    journal = WritingJournal(repo, scope[0])
    ref = journal.record(dict(text_blob=blob.model_dump(mode="json")))
    sizes = []
    original = repo.objects.iter_read

    def chunks(*args, **kwargs):
        for chunk in original(*args, **kwargs):
            sizes.append(len(chunk))
            yield chunk

    monkeypatch.setattr(repo.objects, "iter_read", chunks)
    monkeypatch.setattr(repo.objects, "read", lambda *args: pytest.fail("whole-blob read is forbidden"))
    value = verified_text(repo, scope[0], ref, blob)
    assert sizes == []
    assert len(value) == len(text) and value[2390:9610] == text[2390:9610]
    assert max(sizes) <= 1024 * 1024 and len(sizes) > 1
    assert value.find("🚀 exact", 16000) == text.find("🚀 exact", 16000)
    before = len(sizes)
    assert verified_text(repo, scope[0], ref, blob) == value
    assert value[-50:] == text[-50:] and len(sizes) == before
    with repo.database.transaction() as tx:
        query(
            tx, "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a", p=scope[0], a=repo.actor_id
        )
    with pytest.raises(AccessDenied):
        value[:10]


def test_job_reuses_verified_text_across_bindings_then_releases_all_files(repo, scope, monkeypatch):
    from contextvars import copy_context

    from podgen.domain.errors import ContractError
    from podgen.persistence.text_source import text_projections

    journal = WritingJournal(repo, scope[0])
    raw = "a\U0001f680\n".encode()
    blob = repo.save_blob(scope[0], io.BytesIO(raw), "text/plain")
    refs = [journal.record(dict(document=blob.model_dump(mode="json"))) for _ in range(2)]
    original, reads = repo.objects.iter_read, []

    def counted(*args):
        reads.append(args)
        yield from original(*args, block_size=1)

    monkeypatch.setattr(repo.objects, "iter_read", counted)
    for i in range(3):
        with journal.lock(uuid4()), text_projections() as job:
            first = verified_text(repo, scope[0], refs[0], blob)
            assert first[1] == "\U0001f680"
            with text_projections() as nested:
                assert nested is job
                other = verified_text(repo, scope[0], refs[1], blob)
                assert other[::-1] == raw.decode()[::-1]
            assert len(reads) == i + 1
            late = copy_context()
            ((stream, size),) = job.files.values()
            assert size == job.retained == 12
        assert stream.closed and not job.files and not job.retained
        with pytest.raises(ContractError, match="text_projection_scope_closed"):
            late.run(str, first)
        assert len(reads) == i + 1


def test_text_projection_eviction_and_failed_verification_do_not_retain_files(repo, scope):
    from podgen.persistence.text_source import text_projections

    journal = WritingJournal(repo, scope[0])

    def document(raw):
        blob = repo.save_blob(scope[0], io.BytesIO(raw), "text/plain")
        ref = journal.record(dict(document=blob.model_dump(mode="json")))
        return verified_text(repo, scope[0], ref, blob)

    a, b, c = [document(v) for v in [b"one", b"two", b"new"]]
    invalid = document(b"valid first bytes\xff")
    large = document(b"long document")
    with pytest.raises(UnicodeDecodeError), text_projections(max_bytes=24, max_files=2) as job:
        assert str(a) == "one" and str(b) == "two"
        first, second = [s for s, _ in job.files.values()]
        assert a[0] == "o" and str(c) == "new"
        assert job.retained == 24 and not first.closed and second.closed
        assert str(b) == "two" and first.closed
        assert str(large) == "long document"
        assert len(job.files) == 1
        assert str(a) == "one" and job.retained == 12
        invalid.verify()
    assert not job.files and not job.retained


def test_projection_in_child_thread_rechecks_a_withdrawal_during_the_download(repo, scope, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from types import SimpleNamespace

    from podgen.persistence.text_source import text_projections

    project = scope[0]
    raw = b"immutable content"
    blob = repo.save_blob(project, io.BytesIO(raw), "text/plain")
    ref = WritingJournal(repo, project).record(dict(document=blob.model_dump(mode="json")))
    value = verified_text(repo, project, ref, blob)
    local = repo.objects

    def remote(*args):
        assert not repo.database.engine.pool.checkedout()
        with repo.database.transaction() as tx:
            query(tx, "DELETE FROM project_members WHERE project_id=:p", p=project)
        yield from local.iter_read(*args)

    monkeypatch.setattr(repo, "objects", SimpleNamespace(iter_read=remote))
    with text_projections() as job, ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(copy_context().run, str, value)
        with pytest.raises(AccessDenied):
            task.result(timeout=10)
        assert len(job.files) == 1
        with pytest.raises(AccessDenied):
            str(value)
        with pytest.raises(AccessDenied):
            len(value)
    assert not job.files


def test_batch_rejects_file_attached_to_a_different_record_in_the_same_project(repo, scope):
    project = scope[0]
    journal = WritingJournal(repo, project)
    files = [repo.save_blob(project, io.BytesIO(raw), "text/plain") for raw in (b"first", b"second")]
    refs = [journal.record(dict(document=blob.model_dump(mode="json"))) for blob in files]
    docs = [
        SimpleNamespace(text=verified_text(repo, project, ref, blob))
        for ref, blob in zip(refs, files, strict=True)
    ]
    with read_sources(docs, prefetch_all=True):
        assert [str(doc.text) for doc in docs] == ["first", "second"]
        with pytest.raises(AccessDenied):
            str(verified_text(repo, project, refs[0], files[1]))
