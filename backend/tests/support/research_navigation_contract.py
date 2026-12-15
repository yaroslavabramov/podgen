"""Shared research navigation contract test inputs and helpers."""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.research.materials.contracts import ResearchPacket, ResearchSource
from podgen.research.materials.sections import partition, source_mapping
from podgen.runtime.evaluation.research_inputs import ResearchMaterials
from podgen.runtime.models.research_tools import ResearchTools
from podgen.writing.editorial_contract import Assignment, SourceDocument
from podgen.writing.materials import AuthorDocument
from podgen.writing.source_tools import SourceCorpus
from tests import FIXTURES
from tests.own_plan_provider import proposal

ROOT = Path(__file__).resolve().parents[3]


BASELINE = FIXTURES / "research-navigation"


SOURCE_TEXT = "An original record: 33 seconds.\r\nТочное свидетельство 😀.\r\n" * 100


SOURCE_NUMBERS = (2, 11, 20, 31, 44, 56, 58, 63)


REPORT = (
    "# Full research\n\n"
    + "RESEARCH_ONLY: полное объяснение ёжика 😀.\r\n" * 600
    + "SELECTED_SECTION_TAIL [cite: 11]\n\n## Consequences\n\n"
    + "A separate account. [cite: 2]\n\n**Sources:**\n"
    + "\n".join(f"{n}. [Record {n}](https://example.org/document/{n})" for n in SOURCE_NUMBERS)
    + "\n"
)


def _profile(stage):
    writer = stage == "draft" or stage.startswith("revise-")
    return SimpleNamespace(
        provider="anthropic" if writer else "openai",
        api_family="messages" if writer else "responses",
        adapter_version="anthropic-messages-v2" if writer else "openai-responses-v1",
        allowed_roles=["planner", "plan_reviewer", "writer", "editorial_reviewer"],
        structured_output_mode="json_schema",
        fallback_profile_refs=[],
        output_limit=24576,
        context_limit=200000,
        model_revision_or_alias=(
            "claude-opus-5-5"
            if writer
            else "gpt-6.1-sol"
            if stage in ("plan", "plan-revise")
            else "gpt-6.1-terra"
        ),
        generation_parameters=dict(
            reasoning=dict(effort="medium"), text=dict(verbosity="high"), store=False, background=False
        ),
        timeout_policy=dict(rpc_timeout_seconds=60, poll_deadline_seconds=60),
    )


@pytest.fixture
def research_materials():
    assignment = json.loads((ROOT / "evals/editorial-inputs/v1/snow-pump/shared.json").read_text())[
        "assignment"
    ]
    assignment["key"] = "navigation-contract"
    report_ref = RuntimeRef(record_kind="tool_execution", record_id=uuid4())
    source_ref = ArtifactRef(kind="SourceRepresentation", artifact_id=uuid4(), revision_id=uuid4())
    documents = [
        SourceDocument(
            key=key, title=title, source_path=path, sha256=sha256(text.encode()).hexdigest(), purpose=purpose
        )
        for key, title, path, text, purpose in (
            ("report", "Complete research", "raw/report.md", REPORT, "dossier"),
            ("record", "Original record", "raw/record.txt", SOURCE_TEXT, "primary"),
        )
    ]
    sources = [
        ResearchSource(
            source_id=f"S{n}",
            reported_url=f"https://example.org/document/{n}",
            report_number=n,
            title=f"Record {n}",
            status="available" if n == 11 else "unavailable" if n == 44 else "not_acquired",
            document="record" if n == 11 else None,
            representation_ref=source_ref if n == 11 else None,
            coverage="Full retained text" if n == 11 else None,
            limitations=["The document could not be retrieved."] if n == 44 else [],
        )
        for n in SOURCE_NUMBERS
    ]
    mapping = source_mapping(REPORT)
    packet = ResearchPacket(
        assignment=Assignment.model_validate(assignment),
        research_assignment={"user_request": "Original commission, not an added writing obligation"},
        documents=documents,
        sections=partition(
            REPORT, sources={n: dict(url=row["url"], source_id=f"S{n}") for n, row in mapping.items()}
        ),
        sources=sources,
        report_result_ref=report_ref,
        source_result_refs=[],
    )
    return ResearchMaterials(
        packet,
        RuntimeRef(record_kind="user_input", record_id=uuid4()),
        (
            AuthorDocument(documents[0].source_path, REPORT, documents[0].sha256, report_ref),
            AuthorDocument(documents[1].source_path, SOURCE_TEXT, documents[1].sha256, source_ref),
        ),
    )


def _tools(materials):
    return ResearchTools(
        SimpleNamespace(execution=SimpleNamespace(prepare=lambda *args, **kwargs: None)),
        dict(invocation_id=uuid4(), run_id=uuid4()),
        SourceCorpus(materials),
        None,
        lambda: None,
    )


def _plan(materials):
    selected = materials.packet.sections[0].material_id
    value = proposal(dict(material_catalog=[selected], speaker_labels=materials.speaker_labels), "navigation")
    value.pop("limitations")
    for act in value["plan"]["acts"]:
        act.pop("limitations_to_voice")
    value["plan"]["ending"] = dict(
        last_moment="The recorded result.", why_end_here="The question is answered.", promises_to_close=[]
    )
    return value
