"""Human references resolve from the run's frozen packet, never current workspace names."""

import json
from collections import Counter

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.research.materials.contracts import ResearchPacket
from podgen.runtime.editorial.contracts import run_manifest_ref
from podgen.writing.model_references import CATALOG_KEY, ModelReferences


class AliasedNames(dict):
    def __init__(self, names, references):
        super().__init__(names)
        self.aliases = dict(zip(references.card_ids, references.aliases, strict=True))


def frozen_names(journal, run_id, manifest):
    ref = run_manifest_ref(run_id)
    return names_from_materials(
        manifest, journal.read_blob(ref, BlobRef.model_validate(manifest["materials_blob"]))
    )


def names_from_materials(manifest, raw):
    frozen = json.loads(raw)
    parsed = ResearchPacket.model_validate(frozen["editorial_input"])
    names = {row.material_id: row.title for row in parsed.sections}
    references = ModelReferences.restore(manifest[CATALOG_KEY])
    if references != ModelReferences.create(parsed):
        raise ContractError("model_material_catalog_binding_mismatch")
    return AliasedNames(names, references)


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
