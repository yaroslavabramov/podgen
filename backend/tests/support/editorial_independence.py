"""Shared editorial independence test inputs and helpers."""

import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from podgen.research_writing_cli import main as research_main
from podgen.runtime.evaluation.request_payload import request_payload
from tests.editorial_boundary import inject_reviewed_leaks

ROOT = Path(__file__).resolve().parents[3]


def invoke(prefix, command, **options):
    """Replay explicit historical/synthetic cases through the isolated research entrypoint."""
    args = [*prefix, command]
    for key, value in options.items():
        args.extend(["--" + key.replace("_", "-"), str(value)])
    return research_main(args)


def prepare(dataset, case, directory, monkeypatch, *, contaminated=False):
    repo, project, report, writer, planner = dataset
    monkeypatch.setenv("PODGEN_DATABASE_URL", repo.database.engine.url.render_as_string(hide_password=False))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    prefix = ["--project", str(project), "--actor", str(repo.actor_id), "--objects", str(repo.objects.root)]
    data = json.loads((ROOT / f"evals/editorial-inputs/v1/{case}/shared.json").read_text())
    if contaminated:
        inject_reviewed_leaks(data, case)
    (directory / "shared.json").write_text(json.dumps(data, ensure_ascii=False))
    mapping = directory / "source-map.json"
    mapping.write_text(json.dumps(report["file_refs"]))
    ref = directory / "shared-ref.json"
    assert (
        invoke(prefix, "editorial-import", input=directory / "shared.json", source_map=mapping, out=ref) == 0
    )
    common = dict(
        behavior_profile="existing/1",
        review_mode="informed-v1",
        run_id=uuid4(),
        case=case,
        author_ref="@" + str(ref),
        writer_profile=json.dumps(writer.model_dump(mode="json")),
        reviewer_profile=json.dumps(writer.model_dump(mode="json")),
        export_dir=directory / "export",
    )
    own = dict(
        common,
        plan_mode="own-plan",
        planner_profile=json.dumps(planner.model_dump(mode="json")),
        plan_reviewer_profile=json.dumps(planner.model_dump(mode="json")),
    )
    return prefix, common, own, mapping, ref


def payload(body):
    return request_payload(body)


def expected_current_story(proposal, *, plan_selection_contract=None, material_catalog=None):
    """Explicit wire contract, independent of the production projection helpers."""
    plan = proposal["plan"]
    result = dict(
        main_question=plan["main_question"],
        route_summary=plan["route_summary"],
        authority="revisable_authorial_decisions",
        listener_promise=plan["listener_promise"],
        episode_answer=plan["working_answer"],
        ending=deepcopy(plan["ending"]) if "last_moment" in plan["ending"] else None,
        opening={key: plan["opening"][key] for key in ("approach", "question_to_open")},
        duration_strategy=dict(estimated_seconds_range=plan["duration_strategy"]["estimated_seconds_range"]),
        acts=[
            {
                ("suggested_priority" if key == "priority" else key): act[key]
                for key in (
                    "title",
                    "listener_question",
                    "intended_change_in_understanding",
                    "prerequisite_concepts",
                    "transitions",
                    "estimated_seconds_range",
                    "priority",
                )
            }
            for act in plan["acts"]
        ],
        speaker_contributions=[
            dict(
                speaker=host["speaker_id"],
                contribution=host["contribution"],
                interaction_purpose=host["interaction_guidance"],
                speech_register=host["speech_register"],
            )
            for host in plan["host_functions"]
        ],
        unresolved_questions=[
            dict(question=row["question"], why_needed=row["why_needed"])
            for row in proposal["research_requests"]
        ],
    )
    if plan_selection_contract is not None:
        if plan_selection_contract == "plan-material-selection/2":
            refs = {value: f"M{i}" for i, value in enumerate(material_catalog, 1)}
            for scene, source in zip(
                [result["opening"], *result["acts"]], [plan["opening"], *plan["acts"]], strict=True
            ):
                scene["support_refs"] = [refs[key] for key in source["material_refs"]]
        options = plan["duration_strategy"]["optional_material"]
        if options:
            result["material_options"] = dict(
                guidance=(
                    "Conditional extensions or cuts from the plan. Use them when adjusting the "
                    "episode's scope; listing them does not mean every item should be spoken."
                ),
                choices=deepcopy(options),
            )
    return result
