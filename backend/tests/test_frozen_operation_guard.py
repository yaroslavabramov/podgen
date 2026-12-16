"""Frozen access boundaries do not reconstruct or reparse material packets."""

import io
from dataclasses import replace
from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied
from podgen.runtime.evaluation.contracts import WritingRunCommand, command_payload
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.operation_guard import OperationGuard
from podgen.runtime.evaluation.profiles import create_profile
from tests.authorization_helpers import withdraw_blob
from tests.support.research_material_resolver import fixture


@pytest.mark.parametrize("withdraw", ["source", "fixed"])
def test_boundary_reauthorizes_frozen_references_without_rebuilding_materials(
    repo, scope, producer, monkeypatch, withdraw
):
    materials, _, _, _ = fixture(repo, scope, producer, monkeypatch)
    project, _ = scope
    journal = EvaluationJournal(repo, project)
    blob = repo.save_blob(project, io.BytesIO(b"fixed immutable plan"), "text/plain")
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules={"blob": blob.model_dump(mode="json")}),
        producer=producer,
        operation_id=uuid4(),
    )
    fixed = journal.record(dict(blob=blob.model_dump(mode="json")))
    materials = replace(materials, fixed_ref=fixed)
    profile = create_profile(repo, project, model="synthetic-guard", context_limit=100000).ref
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="frozen-guard",
        author_ref=materials.shared_ref,
        writer_profile_ref=profile,
        reviewer_profile_ref=profile,
        fixed_plan_input_ref=fixed,
    )
    manifest = dict(command=command_payload(command))
    journal.create_run(command, manifest)
    checks = []
    guard = OperationGuard(
        generation=repo,
        journal=journal,
        command=command,
        manifest=manifest,
        materials=materials,
        loader=lambda _: pytest.fail("rebuilding frozen materials"),
        checkpoint=lambda: checks.append(True),
    )
    guard()
    assert len(checks) == 2
    if withdraw == "fixed":
        from podgen.persistence.dependencies import DependencyLedger

        DependencyLedger(repo).invalidate(
            project, owner.ref, reason="Test fixed plan withdrawal", category="access"
        )
    else:
        spec = next(spec for spec in materials.packet.documents if spec.purpose == "primary")
        from podgen.domain.contracts.common import BlobRef

        withdraw_blob(repo, project, BlobRef.model_validate(materials.document_bindings[spec.key]["blob"]))
    with pytest.raises(AccessDenied):
        guard()


def test_manifest_reuses_bound_profile_and_rejects_substitution(repo, scope):
    from podgen.domain.errors import ContractError
    from podgen.runtime.evaluation.contracts import run_manifest_ref
    from tests.support.model_step_publication import create_run

    journal, command, _ = create_run(repo, scope)
    run_id = command.run_id
    manifest = run_manifest_ref(run_id)
    bound = journal.execution.prepare(run_id, evaluation=[manifest])

    def prepare(profile):
        return journal.prepare_initial(
            run_id,
            "draft",
            {"input": []},
            dict(manifest_ref=manifest.model_dump(mode="json"), profile_ref=profile.model_dump(mode="json")),
        )

    unrelated = create_profile(repo, scope[0], model="different-model", context_limit=100000).ref
    with pytest.raises(ContractError, match="unbound_private_checkpoint_source"):
        prepare(unrelated)
    prepare(command.writer_profile_ref)
    assert journal.execution.sets[run_id]["set_id"] == bound["set_id"]
