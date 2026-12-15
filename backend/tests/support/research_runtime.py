"""Shared research runtime test inputs and helpers."""

from types import SimpleNamespace

import httpx2

from podgen.runtime.evaluation.source_tool_contract import create
from podgen.runtime.evaluation.wire_budget import MODEL_WINDOW_BUDGET
from tests.support.source_tool_runtime import call as call
from tests.support.source_tool_runtime import final as final
from tests.support.source_tool_runtime import setup


def research_setup(monkeypatch):
    journal, profile, limits, corpus = setup(monkeypatch)
    contract = create(
        SimpleNamespace(name="production/1"),
        SimpleNamespace(packet=SimpleNamespace(contract="research-editorial-input/1")),
    )
    body = journal.request(journal.root)
    body["tools"] = contract["definitions"]
    body["metadata"]["podgen_prompt_cache_layout"] = "research-role-prefix/2"
    journal.root["request_record_id"] = journal.store_request(body)
    journal.snapshot.update(source_tool_contract=contract, role_input_budget=MODEL_WINDOW_BUDGET)
    corpus.material_resolver = None
    return journal, profile, limits, corpus


def invoke(gateway, root, profile, limits, *, guard=lambda: None, totals=None):
    return gateway.invoke(
        root.copy(), profile, limits=limits, totals=totals or dict(input=0, output=0), guard=guard
    )


def answer(body, turn, output):
    return httpx2.Response(
        200,
        json=dict(
            id=f"resp_{turn}",
            model=body["model"],
            metadata=body["metadata"],
            status="completed",
            output=output,
            usage=dict(input_tokens=100, output_tokens=10),
        ),
    )
