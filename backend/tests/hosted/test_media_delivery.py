"""Exercise private range reads through separate storage and membership contexts."""

import asyncio
import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event
from starlette.requests import ClientDisconnect, Request

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.media_blocks import BATCH_BYTES, BLOCK_BYTES
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.web.identity.memberships import MemberChange, change
from podgen.web.media_access import AudioSource
from podgen.web.media_http import serve
from tests.support.web_storage import separate_stores

from .support import sign_in, workspace


def request(span=None, *, method="GET", if_range=None):
    headers = []
    if span is not None:
        headers.append((b"range", span.encode()))
    if if_range is not None:
        headers.append((b"if-range", if_range.encode()))
    return Request(dict(type="http", method=method, headers=headers))


def body(response):
    async def collect():
        return b"".join([chunk async for chunk in response.body_iterator])

    result = asyncio.run(collect())
    assert len(result) == int(response.headers["Content-Length"])
    return result


def record(web, raw):
    project = web.project
    blob = web.repo.save_blob(project, io.BytesIO(raw), "audio/wav")
    ref = EvaluationJournal(web.repo, project).record(dict(audio=blob.model_dump(mode="json")))
    return ref, blob


def source(web, binding):
    return AudioSource(web.repo, web.project, *binding, web.authorize)


def test_http_ranges_and_conditional_download_use_the_exact_bound_audio(repo, monkeypatch):
    web = workspace(repo.database, repo.objects, sign_in(repo.database))
    raw = b"1234567890"
    binding = record(web, raw)
    etag = '"' + binding[1].sha256 + '"'
    head = serve(request("bytes=1-3", method="HEAD"), source(web, binding))
    assert head.status_code == 206 and head.body == b""
    assert head.headers["Content-Length"] == "3"
    assert head.headers["Content-Range"] == "bytes 1-3/10"
    assert head.headers["ETag"] == etag and head.headers["Cache-Control"] == "private, no-store"
    for span, expected in (("bytes=-3", b"890"), ("bytes=8-", b"90"), ("bytes=1-3,2-5", b"23456")):
        part = serve(request(span, if_range=etag), source(web, binding))
        assert part.status_code == 206 and body(part) == expected
    full = serve(request("bytes=1-2", if_range='"stale"'), source(web, binding), filename="example.wav")
    assert full.status_code == 200 and body(full) == raw
    assert full.headers["Content-Disposition"] == 'attachment; filename="example.wav"'
    multiple = serve(request("bytes=1-2,8-50,99-"), source(web, binding))
    assert multiple.status_code == 206
    assert multiple.headers["Content-Type"].startswith("multipart/byteranges; boundary=")
    encoded = body(multiple)
    assert b"Content-Range: bytes 1-2/10\r\n\r\n23\r\n" in encoded
    assert b"Content-Range: bytes 8-9/10\r\n\r\n90\r\n" in encoded
    monkeypatch.setattr(repo.objects, "open_range", lambda *_: pytest.fail("unauthorized object access"))
    for span in ("bytes=999-", "bytes=-0"):
        error = serve(request(span), source(web, binding))
        assert error.status_code == 416 and error.headers["Content-Range"] == "bytes */10"
    for span in ("units=1-2", "bytes=-", "bytes=1-2," * 20):
        assert serve(request(span), source(web, binding)).status_code == 400
    stranger = workspace(repo.database, repo.objects, sign_in(repo.database))
    with pytest.raises(AccessDenied):
        serve(request(), source(stranger, binding))
    other = record(web, b"different")
    with pytest.raises(AccessDenied):
        serve(request(), source(web, (binding[0], other[1])))


def test_private_s3_seeks_use_one_aligned_get_without_a_database_checkout(repo, monkeypatch):
    database = repo.database
    with separate_stores(monkeypatch) as (writer, reader):
        secret = sign_in(database)
        web = workspace(database, reader, secret)
        raw = b"a" * BLOCK_BYTES + b"b" * BLOCK_BYTES + b"c" * BLOCK_BYTES
        binding = record(workspace(database, writer, secret), raw)
        calls, get = [], reader.client.get_object

        def capture(**params):
            assert not database.engine.pool.checkedout()
            response = get(**params)
            calls.append((params.get("Range"), response["ContentLength"]))
            return response

        monkeypatch.setattr(reader.client, "get_object", capture)
        assert serve(request(method="HEAD"), source(web, binding)).status_code == 200
        assert not calls
        start = BLOCK_BYTES + 21
        span = request(f"bytes={start}-{start + 6}")
        assert body(serve(span, source(web, binding))) == b"b" * 7
        assert calls == [(f"bytes={BLOCK_BYTES}-{2 * BLOCK_BYTES - 1}", BLOCK_BYTES)]
        assert body(serve(request(), source(web, binding))) == raw
        assert calls[-1] == (None, len(raw)) and len(calls) == 2
        # A replaced version of the same length must fail before any affected data is sent.
        corrupt = writer.client.put_object(
            Bucket=writer.bucket,
            Key=binding[1].storage_key,
            Body=b"x" * len(raw),
            ContentType="audio/wav",
        )
        with pytest.raises(ContractError, match="blob_integrity_error"):
            serve(span, source(web, binding))
        writer.client.delete_object(
            Bucket=writer.bucket, Key=binding[1].storage_key, VersionId=corrupt["VersionId"]
        )
        assert body(serve(span, source(web, binding))) == b"b" * 7
        calls.clear()
        response = serve(request("bytes=0-1,8-9,20-22"), source(web, binding))
        boundary = response.headers["content-type"].split("boundary=")[1]
        expected = b"".join(
            (
                f"--{boundary}\r\nContent-Type: audio/wav\r\n"
                f"Content-Range: bytes {first}-{last}/{len(raw)}\r\n\r\n"
            ).encode()
            + raw[first : last + 1]
            + b"\r\n"
            for first, last in ((0, 1), (8, 9), (20, 22))
        )
        assert body(response) == expected + f"--{boundary}--\r\n".encode()
        assert calls == [(f"bytes=0-{BLOCK_BYTES - 1}", BLOCK_BYTES)]


@pytest.mark.parametrize("viewer_range", [None, "bytes=0-3,8-11"])
def test_two_streams_share_no_access_and_abort_after_revocation_or_disconnect(
    repo, monkeypatch, viewer_range
):
    db = repo.database
    owner = workspace(db, repo.objects, sign_in(db))
    binding = record(owner, b"s" * (BATCH_BYTES + 8))
    secret = sign_in(db)
    guest = workspace(db, repo.objects, secret)
    change(owner, guest.initiator_id, MemberChange(expected_revision=0, role="viewer"))
    viewer = workspace(db, repo.objects, secret, owner.project)
    streams, metadata, repeated_roles = [], [], []
    original, start = repo.objects.open_range, Barrier(2)

    @contextmanager
    def opened(*args):
        with original(*args) as stream:
            streams.append(stream)
            yield stream

    monkeypatch.setattr(repo.objects, "open_range", opened)

    def read(web):
        grant = source(web, binding)
        response = serve(request(viewer_range if web is viewer else None), grant)
        start.wait(10)
        if web is viewer:
            change(owner, guest.initiator_id, MemberChange(expected_revision=1, role=None))
            with pytest.raises(AccessDenied):
                body(response)
        else:
            assert len(body(response)) == binding[1].byte_length
        assert not grant.graph.nodes

    def track(conn, cursor, sql, *args):
        if "WITH RECURSIVE runtime_reach" in sql:
            metadata.append(sql)
        if "SELECT role FROM project_members" in sql:
            repeated_roles.append(sql)

    event.listen(db.engine, "before_cursor_execute", track)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(read, (owner, viewer)))
    finally:
        event.remove(db.engine, "before_cursor_execute", track)
    assert not repeated_roles
    assert len(metadata) == 2 and len(streams) == 2 and all(stream.closed for stream in streams)

    async def disconnected(message):
        if message["type"] == "http.response.body":
            raise OSError("client left")

    response = serve(request(), source(owner, binding))
    with pytest.raises(ClientDisconnect):
        asyncio.run(response({"type": "http", "asgi": {"spec_version": "2.4"}}, None, disconnected))
    assert streams[-1].closed


def test_nested_source_withdrawn_during_first_fetch_blocks_even_the_headers(repo, scope, monkeypatch):
    from podgen.domain.contracts.common import RuntimeRef
    from podgen.web.store import WebStore
    from tests.authorization_helpers import withdraw_blob

    project = scope[0]
    web = WebStore(repo, project)
    audio = repo.save_blob(project, io.BytesIO(b"derived voice"), "audio/wav")
    original = repo.save_blob(project, io.BytesIO(b"underlying source"), "text/plain")
    child, root = (RuntimeRef(record_kind="user_input", record_id=uuid4()) for _ in range(2))
    repo.append_runtime(project, child, dict(document=original.model_dump(mode="json")))
    repo.append_runtime(
        project, root, dict(origin=child.model_dump(mode="json"), audio=audio.model_dump(mode="json"))
    )
    serving = source(web, (root, audio))
    opened = repo.objects.open_range
    handles = []

    @contextmanager
    def withdrawn(*args):
        with opened(*args) as stream:
            handles.append(stream)
            withdraw_blob(repo, project, original)
            yield stream

    monkeypatch.setattr(repo.objects, "open_range", withdrawn)
    with pytest.raises(AccessDenied):
        serve(request(), serving)
    assert len(handles) == 1 and handles[0].closed and not serving.graph.nodes


def test_new_dependency_between_multipart_ranges_is_checked_before_delivery(repo, producer):
    web = workspace(repo.database, repo.objects, sign_in(repo.database))
    repo, project = web.repo, web.project
    chain = [
        repo.create(
            project,
            "Policy",
            dict(policy_kind="data", rules={"step": step}),
            producer=producer,
            operation_id=uuid4(),
        ).ref
        for step in range(4)
    ]
    with repo.database.transaction() as tx:
        for parent, child in zip(chain[:2], chain[1:3], strict=True):
            repo._edge(tx, project, parent.revision_id, child.revision_id, "uses_content")
    blob = repo.save_blob(project, io.BytesIO(b"two slices"), "audio/wav")
    root = EvaluationJournal(repo, project).record(
        dict(input=chain[0].model_dump(mode="json"), audio=blob.model_dump(mode="json"))
    )
    batches = []

    def capture(conn, cursor, sql, parameters, context, many):
        if "FROM artifact_revisions r WHERE r.revision_id=ANY" in sql:
            batches.append(len(parameters["ids"]))

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        response = serve(request("bytes=0-2,4-9"), source(web, (root, blob)))
        # First read discovers the chain. The first verified slice checks the
        # same three revisions together on a fresh snapshot.
        assert batches == [1, 1, 1, 3]
        assert not repo.database.engine.pool.checkedout()
        with repo.database.transaction() as tx:
            repo._edge(tx, project, chain[2].revision_id, chain[3].revision_id, "uses_content")
        DependencyLedger(repo).invalidate(project, chain[3], category="access", reason="withdrawn")
        batches.clear()
        with pytest.raises(AccessDenied):
            body(response)
        assert batches == [3, 1]
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)


def test_live_episode_revision_and_membership_share_one_read(database, repo, producer, monkeypatch):
    from podgen.domain.errors import Conflict
    from podgen.persistence.read_authorization import read_connection
    from tests.episode_production_support import setup_episode

    secret = sign_in(database)
    web = workspace(database, repo.objects, secret)
    other = workspace(database, repo.objects, sign_in(database))
    config, runner, *_ = setup_episode(
        web.repo, (web.project, None), producer, monkeypatch, enable_browser=False
    )
    saved = runner.journal.prepare(config)
    statements = []

    def capture(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(database.engine, "before_cursor_execute", capture)
    try:
        with read_connection(web.repo) as tx:
            web.authorize_episode(tx, config.run_id, saved["revision"])
            assert web.repo.authorize_project(tx, web.project) == "evaluator"
            assert len(statements) == 1
    finally:
        event.remove(database.engine, "before_cursor_execute", capture)
    with database.read_transaction() as tx:
        with pytest.raises(AccessDenied):
            other.authorize_episode(tx, config.run_id, saved["revision"])
        with pytest.raises(Conflict, match="episode_master_changed"):
            web.authorize_episode(tx, config.run_id, saved["revision"] + 1)
    from podgen.web.identity import sessions

    sessions.logout(database, secret)
    with database.read_transaction() as tx, pytest.raises(AccessDenied):
        web.authorize_episode(tx, config.run_id, saved["revision"])
