"""Explicit creation/migration only. Reading and import never generate or repair card identities."""

from copy import deepcopy
from uuid import uuid4

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError

from .editorial_contract import EditorialInput


def _remap_support(dossier, keys):
    groups = [dossier["summary_support_labels"], *(thread["support_labels"] for thread in dossier["threads"])]
    for refs in groups:
        refs[:] = [keys[ref] for ref in refs]


def new_card_id(existing):
    while True:
        value = "C" + uuid4().hex[:12]
        if value not in existing:
            return value


def upgrade_shared(data):
    packet = EditorialInput.model_validate(data)
    if packet.contract != "editorial-input/1":
        raise ContractError("editorial_upgrade_requires_v1")
    source = packet.model_dump(mode="json")
    result = deepcopy(source)
    result["contract"] = "editorial-input/2"
    mapping = {}
    for card in result["dossier"]["knowledge_cards"]:
        previous = card["label"]
        mapping[previous] = card["card_id"] = new_card_id(set(mapping.values()))
    _remap_support(result["dossier"], mapping)
    result = EditorialInput.model_validate(result).model_dump(mode="json")
    return result, dict(
        contract="editorial-card-migration/1",
        source_digest=digest(source),
        target_digest=digest(result),
        card_ids=mapping,
    )
