"""Shared source tool runtime test inputs and helpers."""

import json
from types import SimpleNamespace

from podgen.runtime.evaluation.source_tool_contract import create
from tests.source_tool_runtime_support import MemoryJournal, install_memory_turns


class Corpus:
    def __init__(self):
        self.calls = []

    def execute(self, name, arguments, **options):
        self.calls.append((name, arguments, options))
        return {"passage": {"read_id": options["read_id"], "text": "Full exact source passage"}}


def setup(monkeypatch, provider="openai", turns=3):
    install_memory_turns(monkeypatch)
    contract = create(SimpleNamespace(name="production/1"))
    contract["max_model_turns"] = turns
    body = dict(
        model="test-model",
        instructions="Read sources.",
        input=[dict(role="user", content=[dict(type="input_text", text="Episode")])],
        tools=contract["definitions"],
        tool_choice="auto",
        parallel_tool_calls=False,
        metadata={"podgen_invocation_id": "root"},
        max_output_tokens=24576,
        reasoning={"effort": "high"},
        text={
            "format": {
                "type": "json_schema",
                "name": "answer",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"answer": {"type": "string"}},
                    "required": ["answer"],
                    "additionalProperties": False,
                },
            }
        },
        store=False,
    )
    if provider == "openai":
        body["include"] = ["reasoning.encrypted_content"]
    journal = MemoryJournal({"behavior_profile": "production/1", "source_tool_contract": contract}, body)
    profile = SimpleNamespace(
        provider=provider,
        output_limit=24576,
        context_limit=100000,
        generation_parameters={"store": False},
        timeout_policy={},
    )
    limits = SimpleNamespace(max_total_input_tokens=1000000, max_total_output_tokens=1000000)
    return journal, profile, limits, Corpus()


def call(number):
    return dict(
        type="function_call",
        call_id=f"call_{number}",
        name="read_source",
        status="completed",
        arguments=json.dumps(dict(source_id="S1", start=0, end=4000)),
    )


def final():
    return dict(
        type="message",
        role="assistant",
        status="completed",
        content=[dict(type="output_text", text='{"answer":"done"}')],
    )
