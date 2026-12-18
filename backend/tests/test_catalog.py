from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.catalog import ConfigRefResolver
from podgen.persistence.database import query
from tests.support.catalog import catalog as catalog


def test_published_exact_configuration_only_and_catalog_revocation(catalog):
    f, tenant = catalog
    resolver = ConfigRefResolver(f.repo)
    source_ref = ArtifactRef.model_validate(f.policies["source"])
    with pytest.raises(AccessDenied):
        resolver.resolve(tenant, source_ref, expected_kind="Policy")
    publication = resolver.publish(f.project, source_ref, [tenant])
    assert (
        resolver.resolve(tenant, source_ref, expected_kind="Policy", expected_subtype="source").ref
        == source_ref
    )
    with pytest.raises(ContractError, match="configuration_subtype_mismatch"):
        resolver.resolve(tenant, source_ref, expected_kind="Policy", expected_subtype="audio")
    with pytest.raises(AccessDenied):
        resolver.resolve(
            tenant, source_ref.model_copy(update={"kind": "ModelProfile"}), expected_kind="ModelProfile"
        )
    with pytest.raises(AccessDenied):
        resolver.publish(f.project, f.note().ref, [tenant])
    # Tenant artifact gets a typed catalog link, not a bypass of tenant FK.
    tenant_note = f.repo.create(
        tenant,
        "ResearchNote",
        f.note().payload,
        producer=f.producer,
        operation_id=uuid4(),
        input_refs=[source_ref],
    )
    assert f.repo.get(tenant, tenant_note.ref)
    resolver.revoke(f.project, publication.publication_id, "test-withdraw-publication")
    with pytest.raises(AccessDenied):
        resolver.resolve(tenant, source_ref, expected_kind="Policy")


def test_private_custom_voice_is_not_catalog_publishable(catalog):
    f, tenant = catalog
    private = f.make(
        "VoiceProfile",
        f.voice.payload
        | {"voice_kind": "authorized_custom", "authorization_ref": f.bundle.ref.model_dump(mode="json")},
    )
    with pytest.raises(AccessDenied):
        ConfigRefResolver(f.repo).publish(f.project, private.ref, [tenant])
    # Generation principal cannot elevate membership into catalog publishing.
    with f.repo.database.transaction() as tx:
        query(
            tx,
            "UPDATE project_members SET role='editor' WHERE project_id=:p AND actor_id=:a",
            p=f.project,
            a=f.repo.actor_id,
        )
    with pytest.raises(AccessDenied):
        ConfigRefResolver(f.repo).publish(
            f.project, ArtifactRef.model_validate(f.policies["source"]), [tenant]
        )
