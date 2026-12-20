"""Cross-artifact bindings; semantic review remains a separate owner."""

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import ContractError


def validate_bindings(repo, tx, project_id, kind, payload, refs, *, inputs=None, prepared=None):
    if kind != "SourceRepresentation":
        return
    profile_ref = ArtifactRef.model_validate(payload["extractor"]["profile_ref"])
    profile = (
        inputs.resolve(profile_ref) if inputs is not None else repo._resolve(tx, project_id, profile_ref)
    )["payload"]
    if profile_ref.kind != "ProcessingProfile" or profile["profile_kind"] != "extraction":
        raise ContractError("extractor_profile_subtype_mismatch")
    for actual, expected, code in (
        (payload["extractor"]["name"], profile["implementation"], "extractor_implementation_mismatch"),
        (payload["extractor"]["version"], profile["version"], "extractor_version_mismatch"),
        (
            payload["extractor"]["configuration_hash"],
            digest(profile["configuration"]),
            "extractor_configuration_mismatch",
        ),
    ):
        if actual != expected:
            raise ContractError(code)
