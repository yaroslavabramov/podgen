"""A retained execution has the same access conditions as a freshly bound graph."""

from concurrent.futures import ThreadPoolExecutor
from operator import itemgetter
from threading import Barrier
from uuid import uuid4

import pytest

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.contracts.runtime import RevocationRecord
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.catalog import ConfigRefResolver
from podgen.persistence.database import query
from podgen.persistence.decisions import AcceptanceLedger
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind, publish_with_refresh, refresh, refresh_stale
from podgen.persistence.execution.live import StaleInputs, authorize, authorize_many
from podgen.persistence.repository import timestamp
from tests.factories import Factory
from tests.support.catalog import catalog as catalog
from tests.support.dependencies import accepted, event_for, report
from tests.support.execution_input_sets import inputs, isolated_series, publish
from tests.support.execution_input_sets import source as input_source
from tests.support.migrations import migration_database as migration_database


def extend(repo, project, root, ref, purpose="generation"):
    return bind(repo, project, root["run_id"], [dict(purpose=purpose, ref=ref.model_dump(mode="json"))])


def check_action(repo, project, bound):
    return publish_with_refresh(
        repo, project, lambda tx: authorize(repo, tx, project, bound["set_id"], action=True)
    )


def conditions(repo, project, bound):
    with repo.database.read_transaction() as tx:
        rows = query(
            tx,
            """SELECT r.*,x.resource_hash FROM execution_input_resources r
               JOIN execution_input_expansions x USING(project_id,run_id,set_id)
               WHERE project_id=:p AND set_id=:s
               ORDER BY purpose,resource_kind,owner_project_id,identity""",
            p=project,
            s=bound["set_id"],
        )
        return rows.mappings().all()


def compare_rebuild(repo, project, bound):
    before = conditions(repo, project, bound)
    # The persisted digest is the original canonical array of the complete
    # generation in purpose, kind, owner and identity order.
    order = itemgetter("purpose", "resource_kind", "owner_project_id", "identity")
    fields = ("purpose", "resource_kind", "identity", "binding", "read_required", "privacy_required")
    expected = digest(
        [
            {**{key: row[key] for key in fields}, "owner_project_id": str(row["owner_project_id"])}
            for row in sorted(before, key=order)
        ]
    )
    assert {row["resource_hash"] for row in before} == {expected}
    refresh(repo, project, bound["set_id"])
    assert conditions(repo, project, bound) == before


def test_extension_walks_only_new_roots_and_rechecks_prior_generation_access(repo, scope, monkeypatch):
    from podgen.persistence import artifact_frontier, runtime_frontier

    project = scope[0]
    journal, root, prior, _, blob = inputs(repo, scope, generation=True)
    added = publish(repo, project, root, prior, dict(result="new role output"))
    fresh, _ = input_source(repo, project, b"next input")
    loaded, load = [], runtime_frontier.load

    def observe(tx, owner, identities, known, **options):
        loaded.extend(identities)
        return load(tx, owner, identities, known, **options)

    with monkeypatch.context() as patch:
        patch.setattr(runtime_frontier, "load", observe)
        patch.setattr(artifact_frontier, "load", lambda *_: pytest.fail("old artifact tree revisited"))
        current = extend(repo, project, root, added, "evaluation")
    assert loaded == [added.record_id]
    compare_rebuild(repo, project, current)
    journal.record(dict(private=blob.model_dump(mode="json")))
    assert journal.read(added) == dict(result="new role output")
    with pytest.raises(AccessDenied):
        extend(repo, project, root, fresh, "evaluation")
    with repo.database.read_transaction() as tx:
        assert (
            query(
                tx,
                "SELECT max(generation) FROM execution_input_sets WHERE project_id=:p AND run_id=:r",
                p=project,
                r=root["run_id"],
            ).scalar_one()
            == current["generation"]
        )


def test_extension_preserves_purpose_and_rebuilds_incomplete_predecessor(repo, scope, monkeypatch):
    from podgen.persistence.execution import expansions

    project = scope[0]
    _, root, prior, original, blob = inputs(repo, scope)
    monkeypatch.setattr(expansions, "PAGE_SIZE", 2)
    promoted = extend(repo, project, root, original)
    compare_rebuild(repo, project, promoted)
    assert prior["set_id"] != promoted["set_id"]
    series = isolated_series(repo, project, promoted["set_id"])
    with repo.database.transaction() as tx:
        query(
            tx,
            """DELETE FROM execution_series_resources WHERE project_id=:p AND series_id=:s
               AND resource_kind='blob' AND identity=:key""",
            p=project,
            s=series,
            key=blob.storage_key,
        )
    fresh, _ = input_source(repo, project, b"new generation")
    current = extend(repo, project, root, fresh, "evaluation")
    compare_rebuild(repo, project, current)
    assert {
        row["purpose"] for row in conditions(repo, project, current) if row["identity"] == blob.storage_key
    } == {"evaluation", "generation"}


def test_extension_includes_semantic_provenance_attached_after_initial_binding(repo, scope):
    from podgen.persistence.private_journal.store import save
    from podgen.runtime.editorial.journal import WritingJournal
    from tests.support.private_journal_core import prepare_private

    project = scope[0]
    _, root, prior, original, _ = inputs(repo, scope)
    existing, _ = input_source(repo, project, b"untouched successor")
    successor = extend(repo, project, root, existing, "evaluation")
    before = conditions(repo, project, successor)
    producer = prepare_private(repo, project)
    save(WritingJournal(repo, project), producer)
    with repo.database.transaction() as tx:
        query(
            tx,
            """INSERT INTO semantic_execution_links(project_id,runtime_record_id,entry_id)
               VALUES(:p,:r,:entry)""",
            p=project,
            r=original.record_id,
            entry=producer.entry_id,
        )
    refresh(repo, project, prior["set_id"])
    assert conditions(repo, project, successor) == before
    fresh, _ = input_source(repo, project, b"late semantic attachment")
    compare_rebuild(repo, project, extend(repo, project, root, fresh, "evaluation"))


def test_concurrent_extensions_keep_both_admissions_when_retried(repo, scope):
    project = scope[0]
    _, root, prior, *_ = inputs(repo, scope)
    refs = [input_source(repo, project, value)[0] for value in (b"first", b"second")]
    barrier = Barrier(2)

    def admit(ref):
        requested = dict(purpose="evaluation", ref=ref.model_dump(mode="json"))
        barrier.wait(10)
        return bind(repo, project, root["run_id"], iter([requested]))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, final = sorted(pool.map(admit, refs), key=itemgetter("generation"))
    assert first["generation"] == prior["generation"] + 1
    assert final["generation"] == first["generation"] + 1
    assert len(final["roots"]) == len(prior["roots"]) + 2
    for ref in refs:
        assert dict(purpose="evaluation", ref=ref.model_dump(mode="json")) in final["roots"]
    with repo.database.read_transaction() as tx:
        points = query(
            tx,
            """SELECT series_id,ordinal,set_id FROM execution_input_points
               WHERE project_id=:p AND run_id=:r AND active ORDER BY ordinal""",
            p=project,
            r=root["run_id"],
        ).all()
    assert len({point.series_id for point in points}) == 1
    assert [point.set_id for point in points[-3:]] == [item["set_id"] for item in (prior, first, final)]
    compare_rebuild(repo, project, final)


def replace_source(f, script, original, replacement):
    f.model = f.make(
        "ProcessingProfile",
        dict(
            profile_kind="extraction",
            implementation="test",
            version="1",
            configuration={},
            input_profile_refs=[],
        ),
    )
    review = report(f, script, original, "replaced", replacements=[replacement.ref])
    record = accepted(f, script, review)
    event = event_for(f, script, review, record, original)
    DependencyLedger(f.repo).revalidate(f.project, event)
    return record


def revoke(f, record):
    AcceptanceLedger(f.repo).revoke(
        f.project,
        RevocationRecord(
            revocation_id=uuid4(),
            acceptance_record_id=record.record_id,
            reason_code="test_recheck",
            basis_refs=[],
            reviewer_ref=record.reviewer_ref,
            created_at=timestamp(),
        ),
    )


def test_replacement_is_readable_only_under_active_authority_but_always_private(
    repo, scope, producer, monkeypatch
):
    f = Factory(repo, *scope, producer).setup()
    source, _ = f.source("original")
    replacement, _ = f.source("replacement")
    script = f.script(input_refs=[source.ref])
    journal, root, unrelated, *_ = inputs(repo, scope)
    bound = extend(repo, f.project, root, script.ref)
    saved = publish(repo, f.project, root, bound, dict(result="retained"))
    payload = dict(source=replacement.ref.model_dump(mode="json"))
    with pytest.raises(ContractError, match="execution_dependency_not_bound"):
        publish(repo, f.project, root, bound, payload)

    record = replace_source(f, script, source, replacement)
    assert journal.read(saved) == dict(result="retained")
    assert check_action(repo, f.project, bound)
    published = publish(repo, f.project, root, bound, payload)
    assert journal.read(published) == payload

    def interrupt(*args):
        raise RuntimeError("rollback after authority insert")

    with monkeypatch.context() as rollback:
        rollback.setattr(repo, "_bump", interrupt)
        with pytest.raises(RuntimeError, match="rollback after authority insert"):
            revoke(f, record)
    # An aborted authority change must leave no watermark. A concurrent commit
    # changes the next operation while preserving an open local snapshot.
    with repo.database.read_transaction() as tx:
        assert authorize(repo, tx, f.project, bound["set_id"], action=True)
        revoke(f, record)
        assert authorize(repo, tx, f.project, bound["set_id"], action=True)
    with repo.database.read_transaction() as tx, pytest.raises(StaleInputs):
        authorize(repo, tx, f.project, bound["set_id"], action=True)
    with pytest.raises(ContractError, match="execution_dependency_not_bound"):
        publish(repo, f.project, root, bound, payload)
    assert journal.read(saved) == dict(result="retained")
    DependencyLedger(repo).invalidate(f.project, replacement.ref, category="access", reason="withdrawn")
    with pytest.raises(AccessDenied):
        repo.get(f.project, script.ref)
    with pytest.raises(AccessDenied):
        journal.read(saved)
    with pytest.raises(AccessDenied):
        check_action(repo, f.project, bound)
    with pytest.raises(AccessDenied):
        publish(repo, f.project, root, bound, dict(result="denied"))
    assert check_action(repo, f.project, unrelated)


def test_catalog_grant_is_checked_across_projects_at_every_boundary(repo, scope, catalog):
    f, tenant = catalog
    resolver = ConfigRefResolver(repo)
    policy = ArtifactRef.model_validate(f.policies["source"])
    publication = resolver.publish(f.project, policy, [tenant])
    journal, root, prior, *_ = inputs(repo, scope)
    bound = extend(repo, tenant, root, policy)
    saved = publish(repo, tenant, root, bound, dict(result="catalog"))
    with repo.database.transaction() as tx:
        query(tx, "DELETE FROM project_members WHERE project_id=:p", p=f.project)
        query(
            tx,
            """UPDATE execution_input_expansions SET owner_versions=owner_versions - CAST(:owner AS text)
               WHERE project_id=:p AND set_id=:s""",
            p=tenant,
            s=bound["set_id"],
            owner=str(f.project),
        )
    with repo.database.read_transaction() as tx, pytest.raises(StaleInputs):
        authorize(repo, tx, tenant, bound["set_id"])
    # Published configuration is public to the tenant without catalog membership.
    assert journal.read(saved) == dict(result="catalog")
    assert check_action(repo, tenant, bound)
    with repo.database.transaction() as tx:
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'operator')", p=f.project, a=repo.actor_id)
    f.note()
    with repo.database.read_transaction() as tx:
        assert authorize(repo, tx, tenant, bound["set_id"], action=True)
    resolver.revoke(f.project, publication.publication_id, "retired")
    with pytest.raises(AccessDenied):
        journal.read(saved)
    with pytest.raises(AccessDenied):
        check_action(repo, tenant, bound)
    with pytest.raises(AccessDenied):
        publish(repo, tenant, root, bound, dict(result="denied"))
    assert check_action(repo, tenant, prior)


def test_revalidation_reaches_inherited_inputs_and_preserves_privacy_after_revocation(repo, scope, producer):
    f = Factory(repo, *scope, producer).setup()
    original, _ = f.source("original")
    script = f.script(input_refs=[original.ref])
    replacement, _ = f.source("replacement")
    _, first_run, *_ = inputs(repo, scope)
    first = extend(repo, f.project, first_run, script.ref)
    result = publish(repo, f.project, first_run, first, dict(result="first"))
    journal, second_run, *_ = inputs(repo, scope)
    child = extend(repo, f.project, second_run, result, "evaluation")
    saved = publish(repo, f.project, second_run, child, dict(result="child"))

    record = replace_source(f, script, original, replacement)
    # The first action after changing the graph can be a new admission.
    successor = extend(repo, f.project, first_run, f.note().ref, "evaluation")
    compare_rebuild(repo, f.project, successor)
    for active in (True, False):
        if not active:
            revoke(f, record)
        assert journal.read(saved) == dict(result="child")
        for bound in (first, child):
            edges = [
                row
                for row in conditions(repo, f.project, bound)
                if row["identity"] == str(replacement.ref.revision_id)
            ]
            assert edges and all(row["read_required"] is active and row["privacy_required"] for row in edges)
            compare_rebuild(repo, f.project, bound)

    # A new direct root can promote an inherited privacy-only condition.
    # Only the successor gains a read edge for that identity.
    promoted = extend(repo, f.project, second_run, replacement.ref, "evaluation")
    compare_rebuild(repo, f.project, promoted)
    for bound, required in ((child, False), (promoted, True)):
        assert [
            row["read_required"]
            for row in conditions(repo, f.project, bound)
            if row["identity"] == str(replacement.ref.revision_id)
        ] == [required]

    DependencyLedger(repo).invalidate(f.project, replacement.ref, category="access", reason="withdrawn")
    with pytest.raises(AccessDenied):
        journal.read(saved)


def test_racing_repairs_touch_only_the_stale_generations_once(repo, scope, producer, monkeypatch):
    from podgen.persistence.execution import inputs as binder

    f = Factory(repo, *scope, producer).setup()
    original, _ = f.source("original")
    script = f.script(input_refs=[original.ref])
    replacement, _ = f.source("replacement")
    _, root, unrelated, *_ = inputs(repo, scope)
    first = extend(repo, f.project, root, script.ref)
    second = extend(repo, f.project, root, f.note().ref, "evaluation")
    replace_source(f, script, original, replacement)
    requests = [(row["set_id"], True) for row in (unrelated, second, first)]
    repairs, barrier = [], Barrier(2)
    replace = binder.replace_expansion

    def track(repo, tx, row, **kwargs):
        repairs.append(row["set_id"])
        return replace(repo, tx, row, **kwargs)

    def compete():
        with repo.database.read_transaction() as tx, pytest.raises(StaleInputs) as stale:
            authorize_many(repo, tx, f.project, requests)
        assert set(stale.value.set_ids) == {first["set_id"], second["set_id"]}
        barrier.wait(10)
        refresh_stale(repo, f.project, stale.value.set_ids)
        with repo.database.read_transaction() as tx:
            assert authorize_many(repo, tx, f.project, requests)

    monkeypatch.setattr(binder, "replace_expansion", track)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(compete) for _ in range(2)]
        for job in jobs:
            job.result(timeout=20)
    assert repairs == [first["set_id"], second["set_id"]]
    for bound in first, second:
        compare_rebuild(repo, f.project, bound)


def test_upgrade_rechecks_a_revoked_legacy_replacement(migration_database, tmp_path, producer):
    from podgen.persistence.batch_insert import insert_rows
    from podgen.persistence.database import json_text
    from podgen.persistence.execution.inputs import normalize
    from podgen.persistence.execution.resources import compile_resources
    from podgen.persistence.objects import FileObjectStore
    from podgen.persistence.repository import Repository
    from tests.support.model_step_publication import create_run

    db, migrate = migration_database
    migrate("0043_audition_contexts")
    project, episode, actor = uuid4(), uuid4(), uuid4()
    with db.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
        query(tx, "INSERT INTO episodes VALUES(:p,:e)", p=project, e=episode)
    repo = Repository(db, FileObjectStore(tmp_path / "objects"), actor, purpose="evaluation")
    f = Factory(repo, project, episode, producer).setup()
    original, _ = f.source("original")
    script = f.script(input_refs=[original.ref])
    replacement, _ = f.source("replacement")
    record = replace_source(f, script, original, replacement)
    _, run, _ = create_run(repo, (project, episode))
    roots = normalize([dict(purpose="generation", ref=script.ref.model_dump(mode="json"))])
    bound = dict(set_id=uuid4())
    with db.transaction() as tx:
        query(
            tx,
            """INSERT INTO execution_input_sets VALUES(:p,:r,:s,0,:identity,CAST(:roots AS json))""",
            p=project,
            r=run.run_id,
            s=bound["set_id"],
            identity=digest(roots),
            roots=json_text(roots),
        )
        # Seed the original flat 0043 projection before revoking its authority.
        resources, versions = compile_resources(repo, tx, project, roots)
        keys = dict(project_id=project, run_id=run.run_id, set_id=bound["set_id"])
        insert_rows(
            tx,
            "execution_input_resources",
            [dict(row, **keys, binding=json_text(row["binding"])) for row in resources],
            json_columns=("binding",),
        )
        resource_hash = digest(
            [dict(row, owner_project_id=str(row["owner_project_id"])) for row in resources]
        )
        insert_rows(
            tx,
            "execution_input_expansions",
            [dict(keys, owner_versions=json_text(versions), resource_hash=resource_hash)],
            json_columns=("owner_versions",),
        )
    assert any(
        row["read_required"] and row["identity"] == str(replacement.ref.revision_id)
        for row in conditions(repo, project, bound)
    )
    revoke(f, record)
    version = DependencyLedger(repo).validity_version(project)

    migrate("0044_execution_dependencies")
    assert DependencyLedger(repo).validity_version(project) == version
    with db.read_transaction() as tx:
        assert (
            query(
                tx,
                "SELECT changed_at FROM execution_dependency_changes WHERE project_id=:p AND subject_id=:a",
                p=project,
                a=script.ref.revision_id,
            ).scalar_one()
            == version
        )
    migrate("0056_execution_input_series")
    with db.read_transaction() as tx, pytest.raises(StaleInputs):
        authorize(repo, tx, project, bound["set_id"], action=True)
    assert check_action(repo, project, bound)
    edges = [
        row for row in conditions(repo, project, bound) if row["identity"] == str(replacement.ref.revision_id)
    ]
    assert edges and all(not row["read_required"] and row["privacy_required"] for row in edges)
    compare_rebuild(repo, project, bound)


def test_single_expansion_and_independent_generations_keep_evaluator_only_roots_separate(repo, scope):
    from podgen.persistence.execution.resources import GenerationBatch, compile_resources
    from tests.support.execution_input_sets import source

    project = scope[0]
    visible, _ = source(repo, project)
    internal, _ = source(repo, project, b"retained evaluator note")
    roots = [
        dict(purpose="evaluation", ref=internal.model_dump(mode="json")),
        dict(purpose="generation", ref=visible.model_dump(mode="json")),
    ]
    with repo.database.read_transaction() as tx:
        rows, versions = compile_resources(repo, tx, project, roots)
        with GenerationBatch(repo, tx) as batch:
            assert (rows, versions) == compile_resources(repo, tx, project, roots, batch=batch)
    selected = {(row["purpose"], row["identity"]) for row in rows if row["resource_kind"] == "runtime"}
    assert selected == {
        ("evaluation", str(visible.record_id)),
        ("generation", str(visible.record_id)),
        ("evaluation", str(internal.record_id)),
    }
