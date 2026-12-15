"""Shared editorial inputs test inputs and helpers."""

import hashlib
import json
from pathlib import Path

import pytest

from podgen.domain.canonical import digest
from podgen.persistence.editorial_documents import import_document
from podgen.runtime.evaluation.editorial_inputs import import_fixed, import_shared

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def editorial(repo, scope):
    project, _ = scope
    data = json.loads((ROOT / "backend/schemas/editorial-input.v1.example.json").read_text())
    raw = "Точная цитата.".encode()
    ref = import_document(
        repo,
        project,
        raw,
        source_path="sources/example/source.txt",
        purpose="primary",
        scope_key="new-independent-assignment",
    )
    data["documents"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
    data["dossier"]["knowledge_cards"][0]["excerpts"][0]["end"] = len(raw.decode())
    mapping = {data["documents"][0]["source_path"]: ref.model_dump(mode="json")}
    shared = import_shared(
        repo, project, data, mapping, original_bytes=json.dumps(data, ensure_ascii=False, indent=3).encode()
    )
    fixed = json.loads((ROOT / "evals/editorial-inputs/v1/gps-clock/fixed-plan.json").read_text())
    fixed["assignment_key"] = data["assignment"]["key"]
    fixed["shared_input_digest"] = digest(data)
    fixed["document"] = {
        "source_path": "editorial/editor-plan.txt",
        "sha256": hashlib.sha256(b"Exact fixed source").hexdigest(),
    }
    plan = fixed["plan"]
    plan["plan"]["host_functions"] = plan["plan"]["host_functions"][:1]
    plan["plan"]["host_functions"][0]["speaker_id"] = "ВЕДУЩИЙ"
    plan["plan"]["opening"]["material_refs"] = ["K1"]
    for act in plan["plan"]["acts"]:
        act["material_refs"] = ["K1"]
    planref = import_document(
        repo,
        project,
        b"Exact fixed source",
        source_path=fixed["document"]["source_path"],
        purpose="fixed_plan",
        scope_key="new-independent-assignment",
    )
    mapping[fixed["document"]["source_path"]] = planref.model_dump(mode="json")
    fixed_ref = import_fixed(repo, project, fixed, mapping, shared)
    return project, data, mapping, shared, fixed_ref, plan
