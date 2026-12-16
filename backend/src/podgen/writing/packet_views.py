"""Shared model-facing assignment and evidence projections."""

import re
from pathlib import PurePosixPath

from podgen.domain.errors import ContractError
from podgen.research.materials.assignment import SourceDocument

from .card_catalog import card_id

UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")


def validate_model_content(value, documents=(), path=""):
    forbidden = set()
    for doc in documents:
        if isinstance(doc, SourceDocument):
            # An unbound document has a path and digest before archival admission.
            source = doc.source_path
        else:
            source = doc.path
            forbidden.add(str(getattr(doc.ref, "record_id", getattr(doc.ref, "revision_id", ""))))
        forbidden.update((source, doc.sha256, PurePosixPath(source).name))

    def walk(item, at):
        if isinstance(item, dict):
            for key, child in item.items():
                walk(child, at + "/" + key)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                walk(child, at + "/" + str(index))
        elif isinstance(item, str):
            if (
                UUID.search(item)
                or re.search(r"\b[0-9a-fA-F]{64}\b", item)
                or any(token and token in item for token in forbidden)
            ):
                raise ContractError("technical_identity_in_role_input", at)

    walk(value, path)


def assignment_view(packet):
    assignment = packet.assignment.model_dump(mode="json")
    assignment.pop("key")
    assignment.pop("duration_estimate", None)
    for field in ("excluded_topics", "style_guidance"):
        if not assignment[field]:
            assignment.pop(field)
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
