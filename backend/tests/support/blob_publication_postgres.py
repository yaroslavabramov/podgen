"""Shared blob publication postgres test inputs and helpers."""

from podgen.persistence.objects import S3ObjectStore
from podgen.persistence.repository import Repository
from tests.blob_store_fakes import DiskS3


def stored_repo(repo, tmp_path):
    s3 = DiskS3(tmp_path / "s3")
    actual = Repository(repo.database, S3ObjectStore(s3, "bucket"), repo.actor_id, purpose=repo.purpose)
    return actual, s3
