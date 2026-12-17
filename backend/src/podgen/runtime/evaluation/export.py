"""Evaluator export: all attempts, full candidates and real request/response bodies."""

import json
from pathlib import Path

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import Conflict
from podgen.persistence.export_files import export_files
from podgen.persistence.private_journal.archive_pages import snapshot
from podgen.persistence.text_projections import text_projections
from podgen.runtime.editorial.journal import WritingJournal

from .export_files import write as _write
from .export_selection import ExportSelection
from .export_stages import export_stages
from .material_names import names_from_materials


def _claim_directory(directory, project, run_id):
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / ".podgen-writing-export.json"
    expected = dict(contract="writing-evaluation-export-v1", project_id=str(project), run_id=str(run_id))
    if marker.is_symlink() or directory.is_symlink():
        raise Conflict("unsafe_export_directory")
    if marker.exists():
        try:
            actual = json.loads(marker.read_text())
        except (ValueError, OSError):
            raise Conflict("invalid_export_directory_marker") from None
        if actual != expected:
            raise Conflict("export_directory_belongs_to_another_run")
    else:
        if any(directory.iterdir()):
            raise Conflict("export_directory_not_empty")
        try:
            with marker.open("x", encoding="utf-8") as output:
                json.dump(expected, output)
        except FileExistsError:
            raise Conflict("export_directory_claim_race") from None


@text_projections()
def export_run(repo, project, run_id, directory, *, owner=None, optional=False):
    source = WritingJournal(repo, project)
    directory = Path(directory)
    with export_files(directory, repo, owner=owner) as (staged, files):
        row = source.run(run_id)
        if row is None:
            if optional:
                return None
            raise Conflict("evaluation_run_missing")
        _claim_directory(directory, project, run_id)
        journal = ExportSelection(source, run_id, row, files)
        with snapshot(journal, run_id, journal.attempt_rows, turns=journal.turn_roots) as archive:
            return _render(journal, row, staged, archive)


def _render(journal, row, directory, archive):
    repo, project, run_id = journal.repo, journal.project, journal.run_id
    manifest = journal.manifest_value
    result = dict(
        run_id=str(run_id),
        case_id=manifest["command"]["case_id"],
        status=row["status"],
        failure_code=row["failure_code"],
        semantic_acceptance=False,
        production_ready=False,
        invocations={},
        additional_conditions=[],
        input_tokens=0,
        output_tokens_known=0,
        unknown_usage_invocations=[],
    )

    from podgen.runtime.models import web_search

    contract = manifest.get("source_tool_contract", {})
    if contract.get("version") == "frozen-corpus-tools/8":
        result["web_search"] = dict(tool_calls=0, search_calls=0, amount_usd=None, uncertain_turns=[])
        if contract.get(web_search.KEY) in web_search.VERSIONED:
            result["web_search"]["unsuccessful_tool_calls"] = 0

    def write_json(path, value):
        _write(directory / path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())

    write_json(Path("manifest.json"), manifest)
    from podgen.runtime.editorial.elapsed_budget import ElapsedBudget

    elapsed = ElapsedBudget.load(journal, manifest)
    if elapsed.authorizations:
        result["authorized_max_elapsed_seconds"] = elapsed.ceiling
        write_json(Path("elapsed-authorizations.json"), elapsed.authorizations)
    if manifest.get("planning_continuation"):
        from .planning_continuation.export import export as export_continuation

        export_continuation(journal, manifest, write_json)
        result["planning_continuation"] = manifest["planning_continuation"]
    from podgen.runtime.editorial.total_input_recovery import effective_ceiling

    ceiling = effective_ceiling(journal, run_id, manifest=manifest, attempts=journal.attempt_rows)
    if ceiling != manifest["command"]["limits"]["max_total_input_tokens"]:
        result["authorized_max_total_input_tokens"] = ceiling
    raw = journal.read_blob(journal.manifest_ref, BlobRef.model_validate(manifest["materials_blob"]))
    _write(directory / "inputs.json", raw)
    from podgen.runtime.editorial.reading_workflow import VERSION

    names = None
    if manifest.get("plan_mode") == "own-plan" or manifest.get("review_workflow") == VERSION:
        names = names_from_materials(manifest, raw)
    del raw
    export_stages(journal, archive, result, write_json, directory)
    if manifest.get("input_contract") == "editorial-role-packets/1":
        from .editorial_input_export import export_inputs

        export_inputs(
            repo,
            project,
            manifest,
            files=journal.files,
            write_json=write_json,
            write_bytes=lambda name, data: _write(directory / name, data),
        )
        from podgen.runtime.editorial.finalization import final_ref, finalization_view, read_finalization

        final = read_finalization(journal, run_id)
        if final is not None:
            result["finalization"] = finalization_view(final, final_ref(run_id))
            for name in ("final", "revise"):
                write_json(Path(name + ".json"), final)
                _write(
                    directory / (name + ".txt"),
                    (
                        "\n\n".join(u["speaker"] + ": " + u["text"] for u in final["output"]["utterances"])
                        + "\n"
                    ).encode(),
                )
    if (
        row["status"] != "plan_ready"
        and manifest.get("review_workflow") == VERSION
        and "writer_material_request" not in result
    ):
        from podgen.runtime.editorial.reading_outcome import read_outcome

        from .reading_export import export_readings

        result.update(
            export_readings(
                journal,
                run_id,
                manifest,
                write_json,
                lambda path, value: _write(directory / path, value.encode()),
                names=names,
                outcome=read_outcome(journal, run_id),
            )
        )
    if manifest.get("plan_mode") == "own-plan":
        from .planning_export import export_planning

        readable, proof = export_planning(journal, run_id, language=manifest["output_language"], names=names)
        if readable is not None:
            _write(directory / "generated-plan.md", readable.encode("utf-8"))
        if proof is not None:
            write_json(Path("planning-clearance.json"), proof)
            if row["status"] == "plan_ready":
                from podgen.runtime.editorial.plan_clearance import clearance_ref

                result.update(
                    accepted_plan_ref=proof["candidate_plan_ref"],
                    accepted_plan_hash=proof["candidate_plan_hash"],
                    plan_review_ref=proof["plan_review_ref"],
                    planning_clearance_ref=clearance_ref(run_id).model_dump(mode="json"),
                )
    if manifest.get("editorial_continuation"):
        from .editorial_continuation.export import export as export_editorial

        result.update(export_editorial(journal, run_id, manifest, write_json))
    write_json(Path("run.json"), result)
    return result
