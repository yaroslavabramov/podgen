"""Retire unbound content objects. Never delete by key or hold SQL locks during S3 calls."""

import hashlib
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID

from podgen.domain.errors import ContractError

from .database import query
from .project_access import lock_project
from .s3_objects import S3ObjectStore

_KEY = re.compile(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/content-v1/([0-9a-f]{64})/([0-9a-f]{64})")


def _unbound(tx, project, keys):
    return (
        query(
            tx,
            """
        SELECT k FROM unnest(CAST(:keys AS text[])) AS wanted(k)
        WHERE EXISTS (SELECT FROM projects WHERE project_id=:p)
          AND NOT EXISTS (SELECT FROM blobs WHERE project_id=:p AND storage_key=k)
          AND NOT EXISTS (SELECT FROM execution_objects WHERE project_id=:p AND storage_key=k)
        """,
            p=project,
            keys=keys,
        )
        .scalars()
        .all()
    )


def _retire(database, project, key, version):
    with database.transaction() as tx:
        lock_project(tx, project)
        # READ COMMITTED. A publisher that won the fence is now visible.
        if not _unbound(tx, project, [key]):
            return False
        query(
            tx,
            """INSERT INTO retired_object_versions(project_id,storage_key,version_id)
                  VALUES (:p,:k,:v) ON CONFLICT DO NOTHING""",
            p=project,
            k=key,
            v=version,
        )
    # A crash or uncertain DELETE can retry the exact same version.
    return True


def _single_version(store, key, cutoff):
    page = store.client.list_object_versions(Bucket=store.bucket, Prefix=key, MaxKeys=2)
    versions = page.get("Versions", [])
    if page.get("IsTruncated") or page.get("DeleteMarkers") or len(versions) != 1:
        return None
    item = versions[0]
    version = item.get("VersionId")
    if (
        not version
        or version == "null"
        or item["Key"] != key
        or not item["IsLatest"]
        or item["LastModified"] >= cutoff
    ):
        return None
    head = store.client.head_object(Bucket=store.bucket, Key=key, VersionId=version)
    metadata = head.get("Metadata", {})
    _, sha, media = _KEY.fullmatch(key).groups()
    if (
        head.get("VersionId") == version
        and metadata.get("sha256") == sha
        and metadata.get("byte-length") == str(head["ContentLength"])
        and hashlib.sha256(head["ContentType"].encode()).hexdigest() == media
    ):
        return version
    return None


def sweep_storage(database, store, *, older_than_days, apply_to=None, now=None):
    if not isinstance(store, S3ObjectStore) or older_than_days < 1:
        raise ContractError("invalid_storage_sweep")
    if apply_to is not None and apply_to != store.bucket:
        raise ContractError("storage_bucket_mismatch")
    if store.client.get_bucket_versioning(Bucket=store.bucket).get("Status") != "Enabled":
        raise ContractError("storage_versioning_required")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=older_than_days)
    result = dict(bucket=store.bucket, dry_run=apply_to is None, scanned=0, eligible=0, deleted=0)
    for page in store.client.get_paginator("list_objects_v2").paginate(Bucket=store.bucket):
        projects = defaultdict(list)
        for item in page.get("Contents", []):
            result["scanned"] += 1
            if item["LastModified"] < cutoff and (match := _KEY.fullmatch(item["Key"])):
                projects[UUID(match[1])].append(item["Key"])
        for project, keys in projects.items():
            with database.read_transaction() as tx:
                candidates = _unbound(tx, project, keys)
            for key in candidates:
                if version := _single_version(store, key, cutoff):
                    result["eligible"] += 1
                    if apply_to is not None and _retire(database, project, key, version):
                        store.client.delete_object(Bucket=store.bucket, Key=key, VersionId=version)
                        result["deleted"] += 1
    return result
