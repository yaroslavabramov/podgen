"""Full native replay with real persisted inputs and archived provider answers. No external calls."""

import json
from pathlib import Path

import pytest

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.persistence.editorial_documents import import_document
from podgen.runtime.editorial.editorial_inputs import import_shared
from podgen.runtime.models.contracts import WireReply
from podgen.runtime.models.messages_wire import messages_request
from podgen.writing.behavior import DEFAULT, resolve_behavior

ROOT = Path(__file__).resolve().parents[2] / "evals"
FIXTURES = Path(__file__).with_name("fixtures") / "narrative-replay"


def read(path):
    return json.loads(path.read_text())


def archived_input(repo, project):
    source = ROOT / "editorial-inputs/current/snow-pump/history/before-percolation-2026-11-08.json"
    packet = read(source)
    refs = {}
    for spec in packet["documents"]:
        path = spec["source_path"]
        src = next(p / path for p in (ROOT, ROOT / "cases/development/wp02-batch-01") if (p / path).is_file())
        ref = import_document(
            repo, project, src.read_bytes(), source_path=path, purpose=spec["purpose"], scope_key="snow"
        )
        refs[path] = ref.model_dump(mode="json")
    return import_shared(repo, project, packet, refs, original_bytes=source.read_bytes())


class ArchiveProvider:
    def __init__(self, calls):
        self.calls = calls
        self.completed = 0

    def submit(self, body, *, client_request_id):
        expected = self.calls[self.completed]
        assert body["metadata"]["podgen_stage"] == expected["stage"]
        assert digest({k: v for k, v in body.items() if k != "metadata"}) == expected["request_sha256"]
        if "messages_sha256" in expected:
            assert digest(messages_request(body)) == expected["messages_sha256"]
        text = (FIXTURES / expected["response_file"]).read_bytes().decode()
        self.completed += 1
        receipt = dict(
            id=f"resp_replay_{self.completed}",
            model=body["model"],
            metadata=body["metadata"],
            status="completed",
            output=[
                dict(
                    type="message",
                    role="assistant",
                    status="completed",
                    content=[dict(type="output_text", text=text)],
                )
            ],
            usage={"input_tokens": 10000, "output_tokens": expected["output_tokens"]},
        )
        return WireReply(json.dumps(receipt).encode())


def test_default_and_named_profile_use_immutable_resources(monkeypatch):
    from podgen.writing import prompts

    def changed(*_, **__):
        raise AssertionError("a released profile consulted editable components")

    monkeypatch.setattr(prompts, "load_instruction_set", changed)
    monkeypatch.setattr(prompts, "load_reading_instructions", changed)
    assert resolve_behavior().name == DEFAULT == "production/1"
    assert resolve_behavior().instructions("draft", "solo").body
    assert resolve_behavior("existing/1").instructions("reader-review", "solo").body
    with pytest.raises(ContractError):
        resolve_behavior("narrative-rebuild/1")
