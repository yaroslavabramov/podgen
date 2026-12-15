"""Shared local readmission test inputs and helpers."""

import json

from podgen import writing_cli
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.profiles import create_profile
from tests.reading_audit_provider import AuditProvider
from tests.support.independent_readings import setup_review

PACKET = dict(from_review="current", evidence_id="B1")


class RetainedWithoutFrozenEvidence(AuditProvider):
    """The first factual recheck keeps the old verdict but cites only part of its frozen evidence."""

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        if body["metadata"]["podgen_stage"] != "fact-review-1":
            return reply
        response = json.loads(reply.body)
        content = response["output"][0]["content"][0]
        value = json.loads(content["text"])
        value["audit"]["claim_checks"][0]["source_refs"] = [PACKET]
        value["previous_dispositions"][0]["disposition"] = "retained"
        content["text"] = json.dumps(value, ensure_ascii=False)
        return type(reply)(json.dumps(response, ensure_ascii=False).encode())


def start(own_dataset, tmp_path, monkeypatch, provider_type=RetainedWithoutFrozenEvidence):
    monkeypatch.setattr("podgen.runtime.evaluation.manifest.MEMORY_VERSION", "shared-packet-evidence/1")
    repo, project, *_ = own_dataset
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    for role, model in (("writer", "claude-opus-5-5"), ("reviewer", "gpt-6.1-terra")):
        ref = create_profile(
            repo,
            project,
            model=model,
            provider="anthropic" if role == "writer" else "openai",
            output_limit=24576,
            context_limit=200000,
            reasoning_effort="medium",
        ).ref
        options[role + "_profile"] = ref.model_dump_json()
    options["behavior_profile"] = "production/1"
    provider = provider_type()
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    monkeypatch.setattr(
        "podgen.runtime.models.anthropic_provider.AnthropicProvider", lambda *a, **k: provider
    )
    return prefix, options, provider, EvaluationJournal(repo, project)


def stages(provider):
    return [body["metadata"]["podgen_stage"] for body in provider.requests]


def resume(prefix, run_id, tmp_path, *extra):
    return writing_cli.main(
        [*prefix, "resume", "--run-id", str(run_id), "--export-dir", str(tmp_path / "export"), *extra]
    )
