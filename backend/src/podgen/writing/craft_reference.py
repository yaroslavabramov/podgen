"""One localized writing reference, frozen as full text rather than reloaded on resume."""

import hashlib

from podgen.domain.errors import ContractError


def pinned_reference(manifest):
    reference = manifest.get("craft_reference")
    if reference is None:
        return None
    language = manifest["output_language"].lower().replace("_", "-").split("-")[0]
    if (
        not isinstance(reference, dict)
        or set(reference) != {"language", "text", "sha256"}
        or reference["language"] != language
        or language != "ru"
        or not isinstance(reference["text"], str)
        or not reference["text"].strip()
        or hashlib.sha256(reference["text"].encode()).hexdigest() != reference["sha256"]
    ):
        raise ContractError("invalid_pinned_craft_reference")
    return reference["text"]
