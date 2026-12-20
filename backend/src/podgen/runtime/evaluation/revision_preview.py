"""Preview uses the same mode, target catalog and private schema as the normal invocation."""

from dataclasses import dataclass

import podgen.runtime.editorial.revision as script_revision
from podgen.domain.errors import Conflict, ContractError
from podgen.writing import prompt_cache
from podgen.writing.model_policy import EXPANSIONS
from podgen.writing.revision.context import from_manifest as revision_context_from_manifest


@dataclass(frozen=True)
class RevisionPreview:
    schema: dict
    inputs: dict


def prepare(
    stage,
    snapshot,
    *,
    script,
    readings,
    shortfall=None,
    composition=None,
    prompt_cache_layout=None,
    revision_context_contract=None,
):
    if snapshot is not None:
        manifest = snapshot.manifest
        if snapshot.script is not None:
            if snapshot.script != script:
                raise Conflict("preview_revision_source_mismatch")
            if composition is not None and composition != snapshot.composition:
                raise Conflict("preview_composition_source_mismatch")
            composition = snapshot.composition
    else:
        if any("revision_scope" not in review for review in readings.values()):
            if composition is not None:
                raise ContractError("revision_scope_required")
            return None
        manifest = dict(
            revision_response_schemas=script_revision.schemas(prompt_cache_layout=prompt_cache_layout),
        )
        if prompt_cache_layout is not None:
            manifest[prompt_cache.KEY] = prompt_cache_layout
    context = revision_context_from_manifest(manifest) if snapshot else revision_context_contract
    from podgen.runtime.editorial.continuation import offset

    selection = script_revision.operation(
        script,
        readings,
        int(stage.rsplit("-", 1)[1]) - 1 + offset(manifest),
        revision_context_contract=context,
        shortfall=shortfall,
        edits_applied=stage in EXPANSIONS.values(),
        final_cut=manifest.get("command", {}).get("editorial_terminal_cut", False),
    )
    state = script_revision.RevisionState(composition, (snapshot.edit_history if snapshot else None) or [])
    return RevisionPreview(script_revision.bound_schema(manifest, selection), state.inputs(selection))
