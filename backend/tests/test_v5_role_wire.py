"""The actual preview/compiler boundary uses creative facts and exact short references."""

from uuid import uuid4

from podgen.runtime.evaluation.material_names import AliasedNames, display_materials
from podgen.runtime.evaluation.plan_target_recovery import request_candidate
from podgen.runtime.evaluation.role_request import compile_role_request
from podgen.runtime.evaluation.role_schema import response_schema
from podgen.writing.model_references import CATALOG_KEY, ModelReferences
from podgen.writing.plan_views import candidate_view
from podgen.writing.projection_versions import V4, V5
from tests.historical_preview import replay_preview as preview_request
from tests.support.editorial_independence import payload
from tests.support.v5_role_wire import fixture


def test_current_roles_use_their_creative_or_checker_view_without_losing_questions():
    materials, refs, plan, profile, script, reader, fact, review = fixture()
    frozen = materials.packet.model_dump(mode="json")
    stages = {
        "plan": {},
        "plan-revise": dict(candidate=plan, plan_review=review),
        "plan-review": dict(candidate=plan),
        "plan-review-revised": dict(candidate=plan),
        "draft": dict(approved_plan=plan),
        "revise": dict(approved_plan=plan, draft=script, feedback=dict(reader, reading_mode="informed")),
        "fact-review": dict(draft=script),
        "revise-1": dict(approved_plan=plan, draft=script, reader_feedback=reader, fact_feedback=fact),
        "reader-review": dict(draft=script),
    }
    wires = {
        stage: payload(preview_request(uuid4(), stage, profile, materials, **inputs))
        for stage, inputs in stages.items()
    }
    for stage in ("plan", "plan-revise", "plan-review", "plan-review-revised"):
        assert set(wires[stage]["dossier"]) == {"knowledge_cards"}
        for card, original, alias in zip(
            wires[stage]["dossier"]["knowledge_cards"],
            materials.packet.dossier.knowledge_cards,
            refs.aliases,
            strict=True,
        ):
            assert card == dict(
                claim=original.story_facts,
                sources=list(
                    dict.fromkeys(
                        d.title
                        for q in original.excerpts
                        for d in materials.packet.documents
                        if d.key == q.document
                    )
                ),
                card_id=alias,
            )
        assert wires[stage]["material_catalog"] == list(refs.aliases)
    assert wires["plan-revise"]["revision_guidance"]["findings"][0]["material_refs"] == ["M1"]
    for stage in ("draft", "revise", "revise-1"):
        assert wires[stage]["support"]
        assert all(set(card) == {"claim", "sources", "ref"} for card in wires[stage]["support"])
        assert all(
            card["claim"] in {c.story_facts for c in materials.packet.dossier.knowledge_cards}
            for card in wires[stage]["support"]
        )
    assert wires["draft"]["story"]["main_question"] == plan["plan"]["main_question"]
    assert (
        wires["draft"]["story"]["acts"][0]["prerequisite_concepts"]
        == plan["plan"]["acts"][0]["prerequisite_concepts"]
    )
    for stage in ("plan-review", "plan-review-revised"):
        assert wires[stage]["dossier"] == wires["plan"]["dossier"]
        assert wires[stage]["candidate_plan"] == refs.translate(candidate_view(plan, projection_version=V5))
    for cards in (wires["fact-review"]["support"],):
        for card, original in zip(cards, materials.packet.dossier.knowledge_cards, strict=True):
            assert card["claim"] == original.claim and card["context"] == original.context
            assert card["limitations"] == list(original.limitations)
    assert wires["fact-review"]["necessary_limits"] == list(materials.packet.dossier.throughline_constraints)
    assert set(wires["reader-review"]) == {
        "script",
        "audience",
        "format",
        "genre",
        "output_language",
        "duration_context",
    }
    assert materials.packet.model_dump(mode="json") == frozen


def test_v4_compiler_remains_native_and_pending_repair_candidate_uses_pinned_map():
    materials, refs, plan, profile, _, _, _, _ = fixture()
    body = compile_role_request(
        uuid4(),
        "plan",
        profile,
        materials,
        "Pinned old prompt.",
        response_schema("plan", "editorial-role-packets/1", projection_version=V4),
        projection_version=V4,
    )
    old = payload(body)
    assert old["material_catalog"] == list(materials.material_catalog)
    assert "threads" in old["dossier"]
    assert all("limitations" in c and "story_facts" not in c for c in old["dossier"]["knowledge_cards"])
    assert request_candidate(
        plan, dict(role_input_contract="editorial-role-packets/1", role_projection_version=V4)
    ) == candidate_view(plan, projection_version=V4)
    context = dict(
        role_input_contract="editorial-role-packets/1",
        role_projection_version=V5,
        **{CATALOG_KEY: refs.as_payload()},
    )
    assert request_candidate(plan, context) == refs.translate(candidate_view(plan, projection_version=V5))


def test_human_names_use_aliases_only_to_disambiguate_and_legacy_export_stays_exact():
    refs = ModelReferences("a" * 64, ("Cfirst", "Csecond", "Cthird"))
    original = dict(Cfirst="Same", Csecond="Same", Cthird="Unique")
    assert display_materials(refs.card_ids, AliasedNames(original, refs)) == "Same [M1], Same [M2], Unique"
    assert display_materials(refs.card_ids, original) == "Same [Cfirst], Same [Csecond], Unique"


def test_dedicated_repair_previews_use_the_same_wire_and_preserve_literal_quotes():
    materials, refs, plan, profile, script, _, fact, review = fixture()
    review["findings"][0]["targets"] = ["/missing/field"]
    wire = payload(
        preview_request(uuid4(), "plan-target-repair", profile, materials, candidate=plan, plan_review=review)
    )
    assert wire["candidate_plan"] == refs.translate(candidate_view(plan, projection_version=V5))
    assert wire["invalid_targets"] and wire["allowed_review_targets"]
    fact["findings"][0]["anchors"][0]["utterance_index"] = 999
    repair = preview_request(uuid4(), "anchor-repair", profile, materials, draft=script, feedback=fact)
    assert repair["metadata"]["podgen_stage"] == "fact-review"
    anchor = payload(repair)
    assert set(anchor) == {"invalid_anchors", "selectors"}
    assert anchor["invalid_anchors"] and anchor["selectors"]
