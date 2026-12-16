"""Independent API and worker clients for an isolated, disposable versioned bucket."""

import os
from contextlib import contextmanager
from uuid import uuid4

import pytest

from podgen.web.storage import open_store, parse_storage


@contextmanager
def separate_stores(monkeypatch):
    endpoint = os.environ.get("PODGEN_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("Set PODGEN_TEST_S3_ENDPOINT to exercise the private S3-compatible server.")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "podgen-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "podgen-test-only-password")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    bucket = "podgen-media-" + uuid4().hex
    config = parse_storage(dict(bucket=bucket, endpoint_url=endpoint, region="us-east-1"), hosted=True)
    writer, reader = open_store(config), open_store(config)
    client = writer.client
    try:
        client.create_bucket(Bucket=bucket)
        try:
            client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
            yield writer, reader
        finally:
            versions = client.list_object_versions(Bucket=bucket)
            for category in ("DeleteMarkers", "Versions"):
                for item in versions.get(category, []):
                    client.delete_object(Bucket=bucket, Key=item["Key"], VersionId=item["VersionId"])
            client.delete_bucket(Bucket=bucket)
    finally:
        writer.close()
        reader.close()
