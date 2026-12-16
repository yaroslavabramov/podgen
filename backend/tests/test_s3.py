"""Real S3-compatible provider test; skipped explicitly without endpoint configuration."""

import io

import pytest

from podgen.domain.errors import ContractError
from tests.support.s3 import versioned_store as versioned_store


def test_real_s3_complete_bytes_checksums_versions_and_repository(
    database, scope, repo, producer, versioned_store
):
    objects = versioned_store
    client, bucket = objects.client, objects.bucket
    payload = ("ТЕСТОВЫЕ байты 🛰️\0е\u0301\n" * 100000).encode()
    first = objects.put(scope[0], io.BytesIO(payload), "application/octet-stream")
    second = objects.put(
        scope[0],
        io.BytesIO(payload),
        "application/octet-stream",
        expected_sha256=first.sha256,
        expected_length=len(payload),
    )
    assert first == second
    assert objects.read(scope[0], first) == payload
    assert objects.read(scope[0], second) == payload
    assert client.head_object(Bucket=bucket, Key=first.storage_key)["VersionId"]
    with pytest.raises(ContractError, match="blob_checksum_mismatch"):
        objects.put(scope[0], io.BytesIO(payload), "application/octet-stream", expected_sha256="0" * 64)
    from podgen.persistence.repository import Repository
    from tests.factories import Factory

    actual = Repository(database, objects, repo.actor_id, purpose="evaluation")
    f = Factory(actual, *scope, producer).setup()
    source, blob = f.source("ТЕСТОВЫЙ source через реальный PostgreSQL и MinIO 🛰️")
    assert actual.read_blob(scope[0], source.ref, blob).decode().endswith("🛰️")
