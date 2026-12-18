"""Full artifact publication: bounded reads, field contracts and storage boundaries."""

from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import query
from tests.factories import Factory
from tests.support.artifact_publication import transaction_guard


@pytest.fixture
def factory(repo, scope, producer):
    return Factory(repo, *scope, producer).setup()


def test_transaction_guard_detects_archive_callback_io(factory, monkeypatch, request):
    from podgen.persistence.archive_authorization import archive_write

    f = factory
    _, blob = f.source()
    transaction_guard(f.repo, monkeypatch, request.addfinalizer)
    with pytest.raises(AssertionError, match="object I/O inside"):
        archive_write(f.repo, f.project, lambda _: f.repo.objects.read(f.project, blob))


def test_each_reference_field_is_validated_after_unique_read(factory):
    f = factory
    source, _ = f.source()
    data = f.policies["data"]
    for occurrence in (
        dict(data_policy_ref=data, source_policy_ref=data),
        dict(source_policy_ref=data, data_policy_ref=data),
    ):
        with pytest.raises(ContractError, match="policy_subtype_mismatch"):
            f.make("SourceRevision", source.payload | dict(source_metadata_evidence=[occurrence]))


def test_blob_verification_is_outside_transaction_and_acl_is_fresh(factory, monkeypatch, request):
    f = factory
    source, _ = f.source()
    transaction_guard(f.repo, monkeypatch, request.addfinalizer)
    original = f.repo.objects.iter_read
    withdrawn = False

    def withdraw_after_read(*args, **kwargs):
        nonlocal withdrawn
        yield from original(*args, **kwargs)
        with f.repo.database.transaction() as tx:
            query(
                tx,
                "DELETE FROM project_members WHERE project_id=:p AND actor_id=:a",
                p=f.project,
                a=f.repo.actor_id,
            )
        withdrawn = True

    monkeypatch.setattr(f.repo.objects, "iter_read", withdraw_after_read)
    with pytest.raises(AccessDenied):
        f.make("SourceRevision", source.payload | dict(source_id=str(uuid4())))
    assert withdrawn
