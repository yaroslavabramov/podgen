"""Shared model-facing assignment and evidence projections."""

from podgen.domain.errors import ContractError

# Technical data is identified by its origin. A quoted hash, UUID or filename
# is ordinary source text and must survive unchanged.
_ARCHIVE_FIELDS = frozenset(
    {
        "record_id",
        "artifact_id",
        "revision_id",
        "storage_key",
        "source_path",
        "sha256",
        "provider_request_id",
        "provider_response_id",
        "raw_response_blob",
    }
)


def validate_model_content(value):
    def walk(item, at):
        if isinstance(item, dict):
            for key, child in item.items():
                location = at + "/" + key
                if key in _ARCHIVE_FIELDS:
                    raise ContractError("technical_identity_in_role_input", location)
                walk(child, location)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, at + "/" + str(index))

    walk(value, "")


def assignment_view(packet):
    """The outer request carries the output language. Preserve distinct client instructions."""
    assignment = packet.assignment.model_dump(
        mode="json", exclude={"key", "duration_estimate", "output_language"}
    )
    for field in ("title", "listener_outcome"):
        if assignment[field] == assignment["question"]:
            del assignment[field]
    for field in ("required_topics", "excluded_topics", "style_guidance"):
        if not assignment[field]:
            del assignment[field]
    return assignment
