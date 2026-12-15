"""A retained execution has the same access conditions as a freshly bound graph."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.contracts.runtime import RevocationRecord
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.catalog import ConfigRefResolver
from podgen.persistence.database import query
from podgen.persistence.decisions import AcceptanceLedger
from podgen.persistence.dependencies import DependencyLedger
from podgen.persistence.execution.inputs import bind, publish_with_refresh
from podgen.persistence.execution.live import authorize
from podgen.persistence.repository import timestamp
from tests.factories import Factory
from tests.support.catalog import catalog as catalog
from tests.support.dependencies import accepted, event_for, report
from tests.support.execution_input_sets import inputs, publish


def extend(repo, project, root, ref, purpose="generation"):
    return bind(repo, project, root["run_id"], [dict(purpose=purpose, ref=ref.model_dump(mode="json"))])


def check_action(repo, project, bound):
    return publish_with_refresh(
        repo, project, lambda tx: authorize(repo, tx, project, bound["set_id"], action=True)
    )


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


def test_replacement_is_readable_only_under_active_authority_but_always_private(repo, scope, producer):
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

    revoke(f, record)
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
    # Published configuration is public to the tenant without catalog membership.
    assert journal.read(saved) == dict(result="catalog")
    assert check_action(repo, tenant, bound)
    with repo.database.transaction() as tx:
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'operator')", p=f.project, a=repo.actor_id)
    resolver.revoke(f.project, publication.publication_id, "retired")
    with pytest.raises(AccessDenied):
        journal.read(saved)
    with pytest.raises(AccessDenied):
        check_action(repo, tenant, bound)
    with pytest.raises(AccessDenied):
        publish(repo, tenant, root, bound, dict(result="denied"))
    assert check_action(repo, tenant, prior)
