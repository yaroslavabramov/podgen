"""Authorization and atomic identity of an admitted writing run's configuration."""

from types import SimpleNamespace
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import event

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import query
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.manifest_prompts import publish_prompts
from podgen.runtime.evaluation.profiles import create_profile, load_profiles


def test_roles_sharing_a_profile_still_require_each_permission(repo, scope):
    project = scope[0]
    ref = create_profile(repo, project, model="gpt-6.1-sol", context_limit=100000, roles=["writer"]).ref
    generation = Repository(repo.database, repo.objects, repo.actor_id, purpose="generation")
    reads = []

    def opened(conn):
        reads.append(conn)

    event.listen(repo.database.engine, "begin", opened)
    try:
        with pytest.raises(ContractError, match="unsupported_evaluation_profile"):
            load_profiles(generation, project, {"draft": ref, "revise-1": ref, "fact-review": ref})
    finally:
        event.remove(repo.database.engine, "begin", opened)
    assert len(reads) == 1


def test_batch_reuses_existing_prompts_and_rolls_back_all_on_conflict(repo, scope):
    project = scope[0]
    command = SimpleNamespace(project_id=project, run_id=uuid4(), plan_editorial_policy="enabled")
    versions = {"plan": "a", "plan-revise": "a", "draft": "b", "fact-review": "c"}
    templates = {"plan": "one", "plan-revise": "one", "draft": "two", "fact-review": "three"}
    first, _ = publish_prompts(repo, command, {"draft": "two"}, versions, ())
    writes = []

    def opened(conn):
        writes.append(conn)

    event.listen(repo.database.engine, "begin", opened)
    try:
        actual, recording = publish_prompts(repo, command, templates, versions, ())
    finally:
        event.remove(repo.database.engine, "begin", opened)
    assert len(writes) == 1 and recording == {}
    assert actual["draft"] == first["draft"]
    assert actual["plan"] == actual["plan-revise"]
    assert publish_prompts(repo, command, templates, versions, ()) == (actual, recording)
    with pytest.raises(Conflict):
        publish_prompts(repo, command, {"review": "new", "draft": "changed"}, versions, ())
    with repo.database.read_transaction() as tx:
        ids = set(
            query(
                tx,
                "SELECT operation_id FROM artifact_revisions WHERE project_id=:p AND kind='PromptDefinition'",
                p=project,
            ).scalars()
        )
    assert ids == {uuid5(command.run_id, "prompt:" + stage) for stage in ("plan", "draft", "fact-review")}
