"""Bind S3 publication to the exact version seen before the SQL commit."""

from .s3_objects import S3ObjectStore


def publish_object(store, project, staged, versions):
    if not isinstance(store, S3ObjectStore):
        return store.publish(project, staged)
    ref, version = store.publish_version(project, staged)
    versions[ref.storage_key] = version
    return ref


def retired(versions):
    """Project fencing under REPEATABLE READ forces retry if a concurrent sweep wins.

    An unversioned response cannot prove that a retired key was replaced.
    """
    if not versions:
        return "false", {}
    return (
        """EXISTS (SELECT FROM retired_object_versions r
        JOIN unnest(CAST(:version_keys AS text[]), CAST(:versions AS text[])) v(key,version)
          ON r.storage_key=v.key AND (v.version IS NULL OR r.version_id=v.version)
        WHERE r.project_id=:p)""",
        dict(version_keys=list(versions), versions=list(versions.values())),
    )
