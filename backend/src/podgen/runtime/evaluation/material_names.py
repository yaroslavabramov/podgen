"""Human references resolve from the run's frozen packet, never current workspace names."""

import json
from collections import Counter
from uuid import uuid5

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.writing.editorial_contract import EditorialInput
from podgen.writing.model_references import CATALOG_KEY, ModelReferences


class AliasedNames(dict):
    def __init__(self, names, references):
        super().__init__(names)
        self.aliases = dict(zip(references.card_ids, references.aliases, strict=True))


def frozen_names(journal, run_id, manifest):
    if manifest.get("input_contract") != "editorial-role-packets/1":
        return None
    ref = RuntimeRef(record_kind="context_assembly", record_id=uuid5(run_id, "manifest"))
    return names_from_materials(
        manifest, journal.read_blob(ref, BlobRef.model_validate(manifest["materials_blob"]))
    )


def names_from_materials(manifest, raw):
    if manifest.get("input_contract") != "editorial-role-packets/1":
        return None
    frozen = json.loads(raw)
    packet = frozen["editorial_input"]
    if packet["contract"] == "research-editorial-input/1":
        from podgen.research.materials.contracts import ResearchPacket

        parsed = ResearchPacket.model_validate(packet)
        names = {row.material_id: row.title for row in parsed.sections}
        references = ModelReferences.restore(manifest[CATALOG_KEY])
        if references != ModelReferences.create(parsed):
            raise ContractError("model_material_catalog_binding_mismatch")
        return AliasedNames(names, references)
    if packet["contract"] != "editorial-input/2":
        return None
    names = {card["card_id"]: card["label"] for card in packet["dossier"]["knowledge_cards"]}
    if CATALOG_KEY in manifest:
        references = ModelReferences.restore(manifest[CATALOG_KEY])
        if references != ModelReferences.create(EditorialInput.model_validate(packet)):
            raise ContractError("model_material_catalog_binding_mismatch")
        return AliasedNames(names, references)
    return names


def display_materials(references, names):
    if names is None:
        return ", ".join(references)
    counts = Counter(names.values())

    def display(value):
        if value not in names:
            raise ContractError("unknown_editorial_report_card", value)
        name = names[value]
        identity = names.aliases[value] if isinstance(names, AliasedNames) else value
        return name + " [" + identity + "]" if counts[name] > 1 else name

    return ", ".join(display(value) for value in references)
