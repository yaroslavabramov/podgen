import io
from unittest.mock import Mock
from uuid import uuid4

import pytest

from podgen.domain.errors import ContractError
from podgen.web.storage import S3Storage, open_store, parse_storage
from tests.support.web_storage import separate_stores


@pytest.mark.parametrize(
    "value",
    [
        "/local/objects",
        {},
        {"bucket": "invalid/bucket"},
        {"bucket": "voices", "secret_access_key": "must not be accepted"},
        {"bucket": "voices", "endpoint_url": "https://id:secret@storage.example.org"},
        {"bucket": "voices", "endpoint_url": "http://storage.example.org"},
        {"bucket": "voices", "endpoint_url": "https://storage.example.org?credential=must-not-leak"},
    ],
)
def test_hosted_storage_requires_private_bucket_without_inline_credentials(value):
    with pytest.raises(ContractError):
        parse_storage(value, hosted=True)


def test_operator_and_api_accept_same_bucket_and_only_local_installations_accept_paths(tmp_path):
    spec = dict(bucket="private-media", region="eu-west-1", endpoint_url="https://storage.example.org")
    assert parse_storage(spec, hosted=True) == parse_storage(spec, hosted=False) == S3Storage(**spec)
    local = open_store(parse_storage(str(tmp_path), hosted=False))
    assert local.root == tmp_path.resolve()
    local.close()


def test_worker_and_api_open_independent_clients_for_the_same_bytes(monkeypatch):
    with separate_stores(monkeypatch) as (writer, reader):
        project, data = uuid4(), b"private sample bytes"
        blob = writer.put(project, io.BytesIO(data), "audio/wav")
        assert reader.client is not writer.client
        assert reader.read(project, blob) == data
        reader.check_available(project, blob)
        with reader.open_range(project, blob, 4, 12) as body:
            close = Mock(wraps=body.close)
            monkeypatch.setattr(body, "close", close)
            assert body.read() == data[4:12]
        close.assert_called_once_with()
        marker = writer.client.delete_object(Bucket=writer.bucket, Key=blob.storage_key)
        with pytest.raises(ContractError, match="blob_integrity_error"):
            reader.check_available(project, blob)
        with pytest.raises(ContractError, match="blob_integrity_error"):
            with reader.open_range(project, blob, 4, 12):
                pytest.fail("a deleted version cannot be served")
        writer.client.delete_object(Bucket=writer.bucket, Key=blob.storage_key, VersionId=marker["VersionId"])
        with reader.open_range(project, blob, 0, len(data)) as body:
            assert body.read() == data
        with pytest.raises(ContractError, match="invalid_blob_scope"):
            reader.read(uuid4(), blob)
