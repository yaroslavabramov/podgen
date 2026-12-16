from podgen.domain.acquisition import VERSION, AcquisitionProfile
from podgen.domain.dispatch import is_hosted
from podgen.domain.errors import ContractError


def load_profile(repo, project_id, profile_ref):
    if profile_ref.kind != "ProcessingProfile":
        raise ContractError("source_acquisition_requires_extraction_profile")
    return parse_profile(repo.get(project_id, profile_ref).payload, hosted=is_hosted())


def parse_profile(payload, *, hosted):
    if payload["profile_kind"] != "extraction":
        raise ContractError("source_acquisition_requires_extraction_profile")
    if payload["implementation"] != VERSION or payload["version"] != "1":
        raise ContractError("source_acquisition_unsupported_profile")
    profile = AcquisitionProfile.model_validate(payload["configuration"])
    if hosted and profile.enable_browser:
        raise ContractError("hosted_browser_acquisition_forbidden")
    return profile
