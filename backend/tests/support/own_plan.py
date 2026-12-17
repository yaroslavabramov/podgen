"""Shared own plan test inputs and helpers."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.database import query
from podgen.persistence.editorial_staging import EditorialStaging
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.runtime.editorial.contracts import RunLimits, WritingRunCommand
from podgen.runtime.editorial.profiles import create_profile
from tests.support.writing_cli import ROOT


@pytest.fixture(scope="module")
def own_dataset(database, tmp_path_factory):
    # This dataset is imported by many independent modules. Release each copy
    # when its last consumer finishes, even when pytest keeps its base directory.
    with TemporaryDirectory(prefix="own-plan-", dir=tmp_path_factory.getbasetemp()) as directory:
        repo = Repository(database, FileObjectStore(Path(directory)), uuid4(), purpose="evaluation")
        project = uuid4()
        with database.transaction() as tx:
            query(tx, "INSERT INTO projects VALUES(:p,'tenant')", p=project)
            query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=repo.actor_id)
        yield _dataset(repo, project)


def _dataset(repo, project):
    report = EditorialStaging(repo).import_directory(project, ROOT)
    writer = create_profile(
        repo, project, model="synthetic-pinned-snapshot", context_limit=1050000, output_limit=32768
    )
    planner = create_profile(
        repo,
        project,
        model="synthetic-pinned-snapshot",
        context_limit=1050000,
        output_limit=32768,
        roles=["planner", "plan_reviewer"],
    )
    return repo, project, report, writer.ref, planner.ref


def command_for(data, case="gps-clock", **changes):
    repo, project, report, writer, planner = data
    changes.setdefault("behavior_profile", "existing/1")
    # These fixtures include the entire source archive in each synthetic model request.
    changes.setdefault("limits", RunLimits(max_total_input_tokens=1_050_000))
    return WritingRunCommand(
        input_contract="legacy-author-materials/1",
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id=case,
        author_ref=RuntimeRef.model_validate(report["author_inputs"][case]),
        writer_profile_ref=writer,
        reviewer_profile_ref=writer,
        planner_profile_ref=planner,
        plan_reviewer_profile_ref=planner,
        plan_mode="own-plan",
        **changes,
    )
