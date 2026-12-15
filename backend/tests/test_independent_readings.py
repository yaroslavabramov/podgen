"""Ordinary CLI, actual Snow script, and local provider doubles: never external inference."""

import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest

from podgen import writing_cli
from podgen.domain.contracts.common import RuntimeRef
from podgen.research_writing_cli import main as research_main
from podgen.runtime.evaluation.contracts import WritingRunCommand
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.reading_outcome import read_outcome
from podgen.runtime.evaluation.reading_workflow import VERSION
from podgen.writing.behavior import resolve_behavior
from tests.stage_pause import pause_before_count
from tests.support.editorial_independence import invoke, payload, prepare
from tests.support.independent_readings import ReadingProvider, setup_review
from tests.support.own_plan import own_dataset as own_dataset

ROOT = Path(__file__).resolve().parents[2]


def test_default_saved_snow_two_isolated_readings_and_repeated_final(own_dataset, tmp_path, monkeypatch):
    prefix, options, script = setup_review(own_dataset, tmp_path, monkeypatch)
    provider = ReadingProvider(("revise", "keep"))
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 0
    assert [r["metadata"]["podgen_stage"] for r in provider.requests] == [
        "reader-review",
        "fact-review",
        "revise-1",
        "reader-review-1",
        "fact-review-1",
    ]
    first, fact, rewrite, final_read, final_fact = map(payload, provider.requests)
    assert set(first) == {"script", "audience", "format", "genre", "output_language", "duration_context"}
    assert first["audience"] == json.loads((tmp_path / "shared.json").read_text())["assignment"]["audience"]
    assert first["genre"] == "podcast"
    assert [
        {k: v for k, v in row.items() if k != "index"} for row in first["script"]["utterances"]
    ] == script["utterances"]
    assert first["script"] == fact["script"]
    assert final_read["script"] == final_fact["script"] != first["script"]
    assert "COLD_REVIEW_SECRET" not in json.dumps(fact)
    assert "COLD_REVIEW_SECRET" not in json.dumps(final_fact)
    assert "FACT_REVIEW_SECRET" not in json.dumps(final_read)
    assert set(fact["factual_remit"]) >= {"question", "required_topics", "knowledge_cutoff"}
    assert not ({"assignment", "story", "plan", "readings", "revision_guidance"} & set(fact))
    assert "evidence" not in rewrite
    assert 0 < len(rewrite["repair_evidence"]) < len(fact["evidence"])
    assert all(
        set(row["supports"]) & set(rewrite["revision_guidance"][1]["findings"][0]["support_labels"])
        for row in rewrite["repair_evidence"]
    )
    assert [r["origin"] for r in rewrite["revision_guidance"]] == ["reader", "fact"]
    assert all("important_limits" not in guidance for guidance in rewrite["revision_guidance"])
    assert rewrite["revision_guidance"][1]["findings"][0]["preserve"] == ["Существенное ограничение."]
    assert "accepted_plan_scenes" not in rewrite.get("editorial_frame", {})
    assert len(rewrite["support"]) == 1  # No plan: only the specific factual repair's support.
    selected = rewrite["revision_guidance"][1]["findings"][0]["support_labels"][0]
    source = next(card for card in fact["support"] if card["label"] == selected)
    assert rewrite["support"][0] == {key: source[key] for key in ("claim", "context", "sources")}
    assert (
        "source_excerpts" not in rewrite["support"][0]
    )  # No explicit narrative selection in this old packet.
    profile = resolve_behavior(options["behavior_profile"])
    assert provider.requests[0]["instructions"] == profile.instructions("reader-review", first["format"]).body
    out = tmp_path / "export"
    assert (out / "final.txt").exists() and "Фактологическая проверка · версия 2" in (
        out / "review-result.md"
    ).read_text()
    outcome = json.loads((out / "review-outcome.json").read_text())
    assert outcome["status"] == "keep" and len(outcome["rounds"]) == 2
    count = len(provider.requests)
    assert invoke(prefix, "resume", run_id=options["run_id"], export_dir=out) == 0
    assert len(provider.requests) == count


@pytest.mark.parametrize("need,expected", [(True, "needs_material"), (False, "revision_limit_exhausted")])
def test_terminal_refusal_keeps_both_readings_and_exact_candidate(
    own_dataset, tmp_path, monkeypatch, need, expected
):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    options["max_script_revisions"] = 0
    provider = ReadingProvider(("revise",), fact_need=need)
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 2
    out = tmp_path / "export"
    outcome = json.loads((out / "review-outcome.json").read_text())
    assert outcome["status"] == expected and len(provider.requests) == 2
    assert (out / "candidate-final.txt").exists() and not (out / "final.txt").exists()
    assert len(outcome["reading_refs"]) == 2
    assert invoke(prefix, "resume", run_id=options["run_id"], export_dir=out) == 2
    assert len(provider.requests) == 2


@pytest.mark.parametrize(
    "invalid",
    ["reader-review", "fact-review", "reader-review-1", "fact-review-1", "reader-review-2", "fact-review-2"],
)
def test_each_role_and_version_has_one_bounded_anchor_repair(own_dataset, tmp_path, monkeypatch, invalid):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    last = 2 if invalid.endswith("-2") else 1
    options.update(max_script_revisions=last, review_anchor_policy="bounded-selection-v1")
    provider = ReadingProvider((*("revise" for _ in range(last)), "keep"), invalid=invalid)
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == (2 if invalid.endswith(f"-{last}") else 0)
    journal = EvaluationJournal(own_dataset[0], own_dataset[1])
    attempts = journal.attempts(options["run_id"], invalid)
    assert [a["attempt_kind"] for a in attempts] == ["role", "anchor_repair"]
    repaired = journal.output(attempts[-1])["output"]
    assert repaired["findings"][0]["observation"].startswith("Сохранённ")
    if invalid.startswith("fact"):
        assert repaired["findings"][0]["support_labels"]
    assert read_outcome(journal, options["run_id"]) is not None


def test_pending_final_reading_resumes_pinned_request_without_repeating_earlier_reads(
    own_dataset, tmp_path, monkeypatch
):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    provider = ReadingProvider(("revise", "keep"))
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    with pause_before_count(options["run_id"], "fact-review-1"):
        invoke(prefix, "run", **options)
    journal = EvaluationJournal(own_dataset[0], own_dataset[1])
    pending = journal.request(journal.invocation(options["run_id"], "fact-review-1"))

    monkeypatch.setattr(
        "podgen.writing.prompts.load_reading_instructions",
        lambda *a: (_ for _ in ()).throw(AssertionError("Must use pinned instructions")),
    )
    assert invoke(prefix, "resume", run_id=options["run_id"], export_dir=tmp_path / "export") == 0
    assert provider.requests[-1] == pending
    assert len(provider.requests) == 5


def test_ordinary_own_plan_default_runs_both_readings(own_dataset, tmp_path, monkeypatch):
    prefix, _, own, _, _ = prepare(own_dataset, "gps-clock", tmp_path, monkeypatch)
    own.pop("review_mode")
    provider = ReadingProvider()
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **own) == 0
    assert [r["metadata"]["podgen_stage"] for r in provider.requests] == [
        "plan",
        "plan-review",
        "draft",
        "reader-review",
        "fact-review",
    ]


def test_direct_command_default_is_independent_and_old_wire_restores_informed(own_dataset):
    repo, project, report, writer, _ = own_dataset
    fields = dict(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="snow-pump",
        author_ref=RuntimeRef.model_validate(report["author_inputs"]["snow-pump"]),
        writer_profile_ref=writer,
        reviewer_profile_ref=writer,
    )
    assert WritingRunCommand(**fields).review_mode == VERSION
    assert (
        WritingRunCommand(**fields, input_contract="legacy-author-materials/1").review_mode == "informed-v1"
    )


def test_explicit_new_listener_metadata_never_falls_back_to_full_brief(own_dataset, tmp_path, monkeypatch):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    data = json.loads((tmp_path / "shared.json").read_text())
    data["assignment"].update(
        key="new-arbitrary-episode",
        audience="FULL_BRIEF_SECRET: колонка на Брод-стрит",
        style_guidance=["STYLE_SECRET: prepared opening and final answer"],
        listener_profile="Взрослые слушатели без специальной подготовки.",
        genre="Документальное расследование",
    )
    source, ref = tmp_path / "new-shared.json", tmp_path / "new-shared-ref.json"
    source.write_text(json.dumps(data, ensure_ascii=False))
    assert (
        invoke(prefix, "editorial-import", input=source, source_map=tmp_path / "source-map.json", out=ref)
        == 0
    )
    options.update(case="new-arbitrary-episode", author_ref="@" + str(ref))
    provider = ReadingProvider()
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 0
    cold = payload(provider.requests[0])
    assert cold["audience"] == data["assignment"]["listener_profile"]
    assert cold["genre"] == data["assignment"]["genre"]
    assert "FULL_BRIEF_SECRET" not in json.dumps(cold)
    assert "STYLE_SECRET" not in json.dumps(cold)


def test_script_import_exact_bytes_idempotent_and_different_json_preserved(
    own_dataset, tmp_path, monkeypatch
):
    prefix, _, script = setup_review(own_dataset, tmp_path, monkeypatch)
    before = json.loads((tmp_path / "script-ref.json").read_text())
    assert invoke(prefix, "script-import", file=tmp_path / "script.json", out=tmp_path / "again.json") == 0
    assert json.loads((tmp_path / "again.json").read_text()) == before
    other = tmp_path / "formatted-script.json"
    other.write_text(json.dumps(script, ensure_ascii=False, indent=2))
    assert invoke(prefix, "script-import", file=other, out=tmp_path / "other-ref.json") == 0
    after = json.loads((tmp_path / "other-ref.json").read_text())
    assert before != after
    journal = EvaluationJournal(own_dataset[0], own_dataset[1])
    assert (
        journal.read(RuntimeRef.model_validate(before))["script_hash"]
        == journal.read(RuntimeRef.model_validate(after))["script_hash"]
    )


def test_preview_matches_ordinary_reading_wire(own_dataset, tmp_path, monkeypatch):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    provider = ReadingProvider()
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 0
    for stage in ("reader-review", "fact-review", "reader-review-2", "fact-review-2"):
        target = tmp_path / (stage + "-preview.json")
        assert (
            invoke(
                prefix,
                "preview",
                shared_ref=options["author_ref"],
                case="snow-pump",
                stage=stage,
                profile=options["reviewer_profile"],
                run_id=options["run_id"],
                draft=tmp_path / "script.json",
                out=target,
            )
            == 0
        )
        preview = json.loads(target.read_text())
        base = stage.removesuffix("-2")
        request = deepcopy(next(r for r in provider.requests if r["metadata"]["podgen_stage"] == base))
        if stage != base:
            from uuid import uuid5

            request["metadata"].update(
                podgen_stage=stage, podgen_invocation_id=str(uuid5(options["run_id"], "invocation:" + stage))
            )
            request["text"]["format"]["name"] = stage.replace("-", "_")
        assert preview["request"] == request and preview["endpoint_called"] is False


def test_two_rewrites_exhaust_limit_only_after_both_final_readings(own_dataset, tmp_path, monkeypatch):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    provider = ReadingProvider(("revise",))
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 2
    stages = [r["metadata"]["podgen_stage"] for r in provider.requests]
    assert stages == [
        "reader-review",
        "fact-review",
        "revise-1",
        "reader-review-1",
        "fact-review-1",
        "revise-2",
        "reader-review-2",
        "fact-review-2",
    ]
    outcome = json.loads((tmp_path / "export/review-outcome.json").read_text())
    assert outcome["status"] == "revision_limit_exhausted" and len(outcome["rounds"]) == 3


def test_strict_failed_anchor_can_resume_with_explicit_address_recovery(own_dataset, tmp_path, monkeypatch):
    prefix, options, _ = setup_review(own_dataset, tmp_path, monkeypatch)
    options["max_script_revisions"] = 0
    provider = ReadingProvider(invalid="reader-review")
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    assert invoke(prefix, "run", **options) == 2
    assert len(provider.requests) == 1
    assert (
        research_main(
            [
                *prefix,
                "resume",
                "--run-id",
                str(options["run_id"]),
                "--export-dir",
                str(tmp_path / "export"),
                "--repair-review-anchors",
            ]
        )
        == 2
    )
    assert len(provider.requests) == 3
    journal = EvaluationJournal(own_dataset[0], own_dataset[1])
    assert journal.invocation(options["run_id"], "reader-review")["status"] == "completed"
    assert read_outcome(journal, options["run_id"])["status"] == "revision_limit_exhausted"


def test_saved_reading_cannot_be_rebound_to_changed_spoken_words(own_dataset, tmp_path, monkeypatch):
    from podgen.domain.errors import Conflict
    from podgen.runtime.evaluation.editorial_inputs import generation_repo, load_editorial_materials
    from podgen.runtime.evaluation.reading_stage import execute_reading_stage

    prefix, options, script = setup_review(own_dataset, tmp_path, monkeypatch)
    provider = ReadingProvider()
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *a, **k: provider)
    with pause_before_count(options["run_id"], "fact-review"):
        invoke(prefix, "run", **options)
    repo, project = own_dataset[:2]
    journal = EvaluationJournal(repo, project)
    manifest = journal.manifest(options["run_id"])
    command = WritingRunCommand.model_validate(manifest["command"])
    generation = generation_repo(repo)
    materials = load_editorial_materials(generation, project, command.author_ref, case_id="snow-pump")
    changed = deepcopy(script)
    changed["utterances"][0]["text"] += " Другие произносимые слова."
    with pytest.raises(Conflict, match="independent_reading_binding_mismatch"):
        execute_reading_stage(
            "reader-review",
            journal=journal,
            gateway=None,
            generation=generation,
            command=command,
            manifest=manifest,
            materials=materials,
            totals=dict(input=0, output=0),
            guard=lambda: None,
            script=changed,
            script_ref=command.initial_script_ref.model_dump(mode="json"),
        )
    assert len(provider.requests) == 1
