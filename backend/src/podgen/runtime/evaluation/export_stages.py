"""Render the fixed stage selection and account for each physical turn once."""

from functools import partial
from itertools import batched
from pathlib import Path

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.editorial import author_material
from podgen.runtime.editorial.provider_rejections import refused_without_generation
from podgen.runtime.editorial.reading_workflow import base_stage
from podgen.runtime.editorial.usage import unsent_without_generation

from .export_archive import export_attempt
from .export_files import projection, write


def _account(result, stage, turns):
    if "web_search" in result and base_stage(stage) == "fact-review":
        result["web_search"]["uncertain_turns"].extend(
            str(turn["invocation_id"]) for turn in turns if turn["status"] == "outcome_unknown"
        )
    result["input_tokens"] += sum(turn["input_tokens"] or 0 for turn in turns)
    result["output_tokens_known"] += sum(turn["output_tokens"] or 0 for turn in turns)
    result["unknown_usage_invocations"].extend(
        str(turn["invocation_id"]) for turn in turns if turn["output_tokens"] is None
    )


def _requests(journal):
    for group in batched(journal.attempt_rows, 64):
        refs = [RuntimeRef(record_kind="tool_execution", record_id=row["request_record_id"]) for row in group]
        yield from journal.read_many(refs)


def export_stages(journal, archive, result, write_json, directory):
    manifest = journal.manifest_value
    requests = _requests(journal)
    turn_roots = set(journal.turn_roots)
    for stage in journal.stages:
        attempts = journal.by_stage[stage]
        if not attempts:
            continue
        for invocation in attempts:
            if invocation["attempt_kind"] == "plan_target_repair":
                result["additional_conditions"].append(
                    dict(
                        kind="plan-target-repair-v1",
                        stage=stage,
                        invocation_id=str(invocation["invocation_id"]),
                        source_invocation_id=str(invocation["parent_invocation_id"]),
                    )
                )
            base = Path("archive") / stage
            if invocation["attempt_index"]:
                base /= f"attempt-{invocation['attempt_index']}"
            recover_web_tail = (
                "web_search" in result
                and base_stage(stage) == "fact-review"
                and invocation["operation_kind"] == "role"
                and invocation["status"] != "completed"
            )
            search_usage = export_attempt(
                journal,
                invocation,
                base,
                write_json,
                directory,
                recover_web_tail=recover_web_tail,
                manifest_snapshot=manifest,
                selection=archive[invocation["invocation_id"]],
                request=next(requests),
                account=partial(_account, result, stage),
            )
            if "web_search" in result and search_usage:
                for key, count in search_usage.items():
                    if count:
                        result["web_search"][key] = result["web_search"].get(key, 0) + count
            if invocation["invocation_id"] in turn_roots:
                continue
            unsent = unsent_without_generation(invocation) or refused_without_generation(invocation)
            if not unsent:
                result["input_tokens"] += invocation["input_tokens"] or 0
            if invocation["output_tokens"] is None and not unsent:
                result["unknown_usage_invocations"].append(str(invocation["invocation_id"]))
            else:
                result["output_tokens_known"] += invocation["output_tokens"] or 0
        selected = attempts[-1]
        result["invocations"][stage] = dict(
            **projection(selected), attempts=[projection(item) for item in attempts]
        )
        if selected["output_record_id"]:
            output = journal.output(selected)
            if output.get("contract") == author_material.CONTRACT:
                stopped = author_material.result(output)
                write_json(Path("material-request.json"), output)
                if stopped["last_script_ref"] is not None:
                    write_json(Path("last-script-ref.json"), stopped["last_script_ref"])
                need = output["material_request"]
                review = f"{need['question']}\n\n{need['why_needed']}\n"
                write(directory / "review-result.md", review.encode())
                result["writer_material_request"] = stopped
                result["review_status"] = stopped["review_status"]
                continue
            write_json(Path(stage + ".json"), output)
            if base_stage(stage) in ("draft", "revise"):
                write(
                    directory / (stage + ".txt"),
                    (
                        "\n\n".join(u["speaker"] + ": " + u["text"] for u in output["output"]["utterances"])
                        + "\n"
                    ).encode(),
                )
