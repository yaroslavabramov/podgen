"""Shared source passage handoff test inputs and helpers."""

from pathlib import Path
from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.evaluation.editorial_inputs import EditorialMaterials
from podgen.writing.editorial_contract import EditorialInput
from tests.own_plan_provider import proposal

ROOT = Path(__file__).resolve().parents[3]


CASE = ROOT / "evals/editorial-inputs/current/snow-pump"


def current_materials():
    packet = EditorialInput.model_validate_json((CASE / "shared.json").read_bytes())
    return EditorialMaterials(packet, RuntimeRef(record_kind="user_input", record_id=uuid4()), ())


def selected_plan(materials):
    plan = proposal(
        dict(material_catalog=materials.material_catalog, speaker_labels=materials.speaker_labels), "offline"
    )
    selected = [
        card.card_id
        for card in materials.packet.dossier.knowledge_cards
        if card.label in ("Осмотр воды", "Доставка воды", "Осмотр Йорка")
    ]
    plan["plan"]["opening"]["material_refs"] = selected[:1]
    for act in plan["plan"]["acts"]:
        act["material_refs"] = selected
    plan["research_requests"] = []
    return plan, set(selected)
