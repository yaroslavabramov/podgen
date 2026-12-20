"""Shared model-facing assignment and evidence projections."""

from podgen.domain.errors import ContractError

from .card_catalog import card_id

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


def evidence_view(packet):
    if packet.contract == "research-editorial-input/1":
        return []
    documents = {d.key: d for d in packet.documents}
    passages = {}
    for card in packet.dossier.knowledge_cards:
        for excerpt in card.excerpts:
            key = (excerpt.document, excerpt.start, excerpt.end)
            if key not in passages:
                passages[key] = dict(source=documents[excerpt.document].title, text=excerpt.text, supports=[])
            key_id = card_id(packet, card)
            if key_id not in passages[key]["supports"]:
                passages[key]["supports"].append(key_id)
    return list(passages.values())
