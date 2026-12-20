"""Structural reference rules for artifact payloads."""

from .contracts.common import ArtifactRef, BlobRef, RuntimeRef
from .errors import ContractError

# Polymorphic basis/context refs deliberately have no nominal restriction.
REF_KINDS = {
    "source_policy_ref": "Policy",
    "data_policy_ref": "Policy",
    "storage_policy_ref": "Policy",
    "publication_policy_ref": "Policy",
    "source_revision_ref": "SourceRevision",
    "representation_ref": "SourceRepresentation",
    "derived_from_representation_ref": "SourceRepresentation",
    "data_retention_policy_ref": "Policy",
    "model_profile_ref": "ModelProfile",
    "fallback_profile_refs": "ModelProfile",
    "prompt_ref": "PromptDefinition",
    "extraction_profile_ref": "ProcessingProfile",
}
POLICY_SUBTYPES = {
    "source_policy_ref": "source",
    "data_policy_ref": "data",
    "data_retention_policy_ref": "data",
}


def walk_values(value, field="", path=""):
    """Yield (field, JSON path, typed ref); never resolve diagnostic aliases."""
    if isinstance(value, dict):
        if set(value) == {"artifact_id", "revision_id", "kind"}:
            ref = ArtifactRef.model_validate(value)
            expected = REF_KINDS.get(field)
            if expected and ref.kind != expected:
                raise ContractError("reference_kind_mismatch", f"{path}: expected {expected}")
            yield field, path, ref
        elif set(value) == {"storage_key", "sha256", "byte_length", "media_type"}:
            yield field, path, BlobRef.model_validate(value)
        elif set(value) == {"record_kind", "record_id"}:
            yield field, path, RuntimeRef.model_validate(value)
        else:
            for key, child in value.items():
                yield from walk_values(child, key, f"{path}/{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_values(child, field, f"{path}/{index}")


def check_subtype(field, payload):
    if field in POLICY_SUBTYPES and payload.get("policy_kind") != POLICY_SUBTYPES[field]:
        raise ContractError("policy_subtype_mismatch", field)
