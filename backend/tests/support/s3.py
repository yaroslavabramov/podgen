"""Isolated versioned bucket on the test endpoint."""

import os
from uuid import uuid4

import pytest

from podgen.persistence.objects import S3ObjectStore


@pytest.fixture
def versioned_store():
    endpoint = os.environ.get("PODGEN_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("PODGEN_TEST_S3_ENDPOINT is unset: real S3 integration not run")
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="podgen-test",
        aws_secret_access_key="podgen-test-only-password",
        region_name="us-east-1",
    )
    bucket = "podgen-wp01-" + uuid4().hex
    client.create_bucket(Bucket=bucket)
    client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    objects = S3ObjectStore(client, bucket)
    try:
        yield objects
    finally:
        objects.close()
