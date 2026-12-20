"""A research packet with a plan, reviews and a profile for offline request compilation."""

from types import SimpleNamespace

from podgen.writing.model_references import ModelReferences
from tests.own_plan_provider import proposal
from tests.support.research_navigation_contract import build_research_materials


def fixture():
    materials = build_research_materials()
    packet = materials.packet
    references = ModelReferences.create(packet)
    plan = proposal(
        dict(
            material_catalog=materials.material_catalog,
            speaker_labels=[s.label for s in packet.assignment.speakers],
        ),
        "native",
    )
    plan["plan"]["acts"][0]["prerequisite_concepts"] = [
        "Understand the initial observation before the conclusion."
    ]
    profile = SimpleNamespace(
        provider="openai",
        api_family="responses",
        adapter_version="openai-responses-v1",
        allowed_roles=["planner", "plan_reviewer", "writer", "editorial_reviewer"],
        structured_output_mode="json_schema",
        fallback_profile_refs=[],
        output_limit=32768,
        context_limit=1050000,
        model_revision_or_alias="synthetic-pinned-snapshot",
        generation_parameters=dict(
            store=False, background=False, reasoning=dict(effort="high"), text=dict(verbosity="high")
        ),
        timeout_policy=dict(rpc_timeout_seconds=1800, poll_deadline_seconds=1800),
    )
    script = dict(utterances=[dict(speaker=packet.assignment.speakers[0].label, text="Exact spoken words.")])
    finding = dict(
        dimension="factuality",
        priority="important",
        anchors=[dict(utterance_index=0, quote="Exact spoken words.")],
        observation="A specific issue.",
        requested_change="Keep its scope.",
        preserve=["Whole condition."],
    )
    common = dict(
        listener_answer="Listener's own inference.",
        important_limits=[],
        strengths=[],
        findings=[],
        research_requests=[],
        duration_note="Not timed.",
        recommendation="revise",
    )
    reader = dict(common, reading_mode="script_only", findings=[dict(finding, dimension="transition")])
    fact = dict(
        common,
        reading_mode="informed",
        findings=[dict(finding, support_labels=[materials.material_catalog[0]])],
    )
    review = dict(
        decision="revise",
        decision_reason="A specific missing connection.",
        listener_answer="A listener inference.",
        important_limits=[],
        strengths=[],
        findings=[
            dict(
                targets=["/plan/main_question"],
                priority="important",
                observation="A specific gap.",
                requested_change="Connect the observation.",
                preserve=[],
                material_refs=[materials.material_catalog[0]],
            )
        ],
        research_requests=[],
        duration_note="Not timed.",
    )
    return materials, references, plan, profile, script, reader, fact, review
