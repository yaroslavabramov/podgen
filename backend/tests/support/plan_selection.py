"""Shared plan selection test inputs and helpers."""

from podgen.runtime.evaluation.preview_snapshot import PreviewSnapshot
from podgen.runtime.evaluation.role_schema import response_schema
from podgen.writing.author_reply import contract_pin
from podgen.writing.model_references import CATALOG_KEY, bind_schema, preview_references
from podgen.writing.plan_selection import KEY
from podgen.writing.projection_versions import V9


def snapshot(materials, profile, stage, contract, *, projection_version=V9):
    refs = preview_references(materials, projection_version)
    manifest = dict(
        role_projection_version=projection_version,
        response_schemas={
            stage: bind_schema(
                response_schema(stage, "editorial-role-packets/1", projection_version=projection_version),
                refs,
            )
        },
        **{CATALOG_KEY: refs.as_payload()},
    )
    if projection_version == V9:
        manifest["writer_response_contract"] = contract_pin(manifest, materials.speaker_labels)
    if contract is not None:
        manifest[KEY] = contract
    return PreviewSnapshot(manifest=manifest, instructions="Exact pinned author instructions.")
