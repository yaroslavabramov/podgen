"""New fact views are isolated, frozen on resume and cached before the changing speech."""

from copy import deepcopy

import pytest

from podgen.domain.errors import ContractError
from podgen.writing import fact_context
from podgen.writing.projections import evidence_view
from podgen.writing.revision.contracts import FACT_VERSION
from tests.source_excerpt_cases import (
    data_and_profile,
)


def test_fact_cautions_are_complete_and_each_identical_note_occurs_once():
    materials, *_ = data_and_profile()
    packet = deepcopy(materials.packet)
    note = "Research caution is not a required spoken qualification."
    packet.dossier.knowledge_cards[0].limitations.append(note)
    packet.dossier.throughline_constraints.append(note)
    values = fact_context.research_cautions(packet)
    assert len([row for row in values if row["note"] == note]) == 1
    assert next(row for row in values if row["note"] == note)["dossier_wide"] is True
    assert {row["note"] for row in values} == set(packet.dossier.throughline_constraints) | {
        text for card in packet.dossier.knowledge_cards for text in card.limitations
    }


def test_nonprimary_quotes_are_context_without_loss_and_only_production_can_enable_the_new_pin():
    materials, *_ = data_and_profile()
    packet = materials.packet.model_copy(
        update={
            "documents": [
                source.model_copy(update={"purpose": "dossier"}) for source in materials.packet.documents
            ]
        }
    )
    primary, context = fact_context.evidence_views(packet)
    assert primary == [] and context == evidence_view(packet)
    old = dict(
        behavior_profile="production/1",
        role_projection_version="editorial-role-projections/9",
        fact_review_schema_version=FACT_VERSION,
    )
    assert fact_context.from_manifest(old) is None
    for extra in (
        {fact_context.KEY: "unknown"},
        {fact_context.KEY: fact_context.VERSION},
    ):
        with pytest.raises(ContractError, match="unsupported_fact_review_context"):
            fact_context.from_manifest(dict(old, **extra))
