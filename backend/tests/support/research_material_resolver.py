"""Shared research material resolver test inputs and helpers."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.material import report as parse_report
from podgen.research.materials.preparation import prepare_complete_materials
from podgen.runtime.evaluation.research_inputs import load_materials
from podgen.sources.acquisition import service
from tests.source_acquisition_support import Fetcher, document, setup


def save_report(journal, text):
    material = parse_report(dict(steps=[dict(type="model_output", content=[dict(type="text", text=text)])]))
    material.pop("text")
    journal.put(
        "result",
        dict(
            status="completed",
            report_text_blob=journal.blob(text.encode(), "text/markdown"),
            material=material,
        ),
    )


def fixture(repo, scope, producer, monkeypatch):
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    project, _ = scope
    request, _ = setup(repo, scope, producer)
    report = "# Report\n\nOriginal explanation. [cite: 11]\n\n**Sources:**\n11. [Document](https://example.com/article)\n"
    journal = ResearchJournal(repo, project, uuid4())
    journal.put(
        "manifest",
        dict(
            config=dict(
                assignment=dict(
                    user_request="Question", output_language="ru", scope=dict(source_mode="open_web")
                ),
                instructions="Research the requested question.",
                profile=dict(agent="deep-research-preview-04-2026"),
            )
        ),
    )
    save_report(journal, report)
    root = Path(__file__).resolve().parents[3]
    assignment = json.loads((root / "evals/editorial-inputs/v1/snow-pump/shared.json").read_text())[
        "assignment"
    ]
    config = dict(
        operation_id=str(uuid4()),
        research_run_id=str(journal.run_id),
        assignment=assignment,
        acquisition=dict(
            profile_ref=request.profile_ref.model_dump(mode="json"),
            rights=request.rights.model_dump(mode="json"),
        ),
    )
    fetcher = Fetcher(
        {
            "https://example.com/article": document(),
            "https://example.com/new": document("Ёжик и точные часы. " * 100, url="https://example.com/new"),
        }
    )

    async def acquire(repo, project, request):
        return await service.acquire_source(repo, project, request, fetcher=fetcher)

    shared = asyncio.run(prepare_complete_materials(repo, project, config, acquire=acquire))
    materials = load_materials(repo, project, shared, case_id=assignment["key"])
    return materials, config, acquire, fetcher
