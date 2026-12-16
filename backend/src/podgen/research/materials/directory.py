"""The immutable document directory shared by source intake and the writing reader."""

from dataclasses import dataclass
from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError

from .contracts import PERSISTED, VERSION, ResearchPacket
from .sections import SECTIONING


@dataclass(frozen=True)
class SourceDirectory:
    shared_ref: RuntimeRef
    packet: ResearchPacket
    bindings: dict
    preparation: dict | None


def open_directory(repo, project, ref, case_id):
    """Resolve the authorized packet and source identities without opening any text."""
    payload = repo.get_runtime(project, ref)
    if (
        payload.get("contract") != PERSISTED
        or payload.get("version") != VERSION
        or payload.get("sectioning") != SECTIONING
    ):
        raise ContractError("unsupported_research_material_contract")
    if ref.record_kind != "user_input" or ref.record_id != uuid5(
        project, "research-editorial-input:" + digest(payload)
    ):
        raise ContractError("research_material_admission_binding_mismatch")
    packet = ResearchPacket.model_validate(payload["content"])
    if packet.assignment.key != case_id:
        raise ContractError("editorial_assignment_mismatch")
    bindings = payload["bindings"]
    if set(bindings) != {doc.key for doc in packet.documents}:
        raise ContractError("research_material_document_bindings_mismatch")
    if len({s.source_id for s in packet.sources}) != len(packet.sources):
        raise ContractError("research_duplicate_source_id")
    for source in packet.sources:
        if source.document is None:
            if source.status in ("available", "partial"):
                raise ContractError("research_readable_source_missing_document")
            continue
        if source.status not in ("available", "partial") or source.document not in bindings:
            raise ContractError("research_unavailable_source_document")
        if source.representation_ref is None or bindings[source.document][
            "ref"
        ] != source.representation_ref.model_dump(mode="json"):
            raise ContractError("research_source_document_binding_mismatch")
    return SourceDirectory(ref, packet, bindings, payload.get("preparation"))
