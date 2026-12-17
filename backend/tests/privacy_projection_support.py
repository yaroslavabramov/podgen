"""Synthetic graph publication and exact projection inspection for PostgreSQL tests."""

from uuid import uuid4

from podgen.persistence.database import json_text, query


def checksum(number):
    return f"{number:064x}"


def projection(tx, project, record):
    result = []
    for table, fields in [
        ("runtime_artifact_refs", "artifact_id,revision_id,kind"),
        ("runtime_runtime_refs", "target_record_id,record_kind"),
        ("runtime_blob_refs", "storage_key,sha256,byte_length,media_type"),
    ]:
        for row in query(
            tx, f"SELECT {fields} FROM {table} WHERE project_id=:p AND record_id=:r", p=project, r=record
        ).mappings():
            ref = dict(row)
            if "target_record_id" in ref:
                ref["record_id"] = ref.pop("target_record_id")
            result.append({key: str(value) if key.endswith("_id") else value for key, value in ref.items()})
    return sorted(result, key=json_text)


def normalized_reference_payload(project):
    """Raw JSON accepted by walk_values, before its Pydantic scalar coercions."""
    a, r = uuid4(), uuid4()
    payload = {
        "raw": "Original \0 text",
        "artifacts": [dict(artifact_id=a.urn, revision_id=r.urn, kind="Policy")],
        "runtimes": [
            dict(record_id=value, record_kind="tool_execution")
            for value in (r.urn, str(r).upper(), r.hex, "{" + str(r) + "}")
        ],
        "blobs": [
            dict(
                storage_key=f"{project}/raw-{index}",
                sha256=checksum(index),
                byte_length=value,
                media_type="text/plain",
            )
            for index, value in enumerate(
                (
                    4,
                    4.0,
                    "4.0",
                    "004.00",
                    "+4.0",
                    "4_0",
                    "1_000.0",
                    "\u20034.0\u00a0",
                    True,
                    False,
                    "-0.0",
                    1e18,
                    1.2345678901234568e18,
                    9223372036854775807,
                    "9223372036854775807",
                )
            )
        ],
    }
    return payload
