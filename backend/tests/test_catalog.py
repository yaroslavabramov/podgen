import io
from uuid import uuid4

import pytest

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.contracts.runtime import PublishedAsset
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
        f.repo.get(tenant, tenant_note.ref)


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


def test_revoked_published_audition_cannot_be_read_through_another_publication(catalog):
    f, tenant = catalog
    resolver = ConfigRefResolver(f.repo)
    resolver.publish(f.project, ArtifactRef.model_validate(f.policies["data"]), [tenant])
    blob = f.repo.save_blob(f.project, io.BytesIO(b"SYNTHETIC private audition"), "audio/test")
    asset = PublishedAsset(blob_ref=blob, media_metadata={"test_data": True}, allowed_roles=["evaluator"])
    resolver.publish(f.project, f.model.ref, [tenant], published_assets=[asset])
    alias = f.make("ModelProfile", f.model.payload | {"model_id": "synthetic-audition-alias"})
    resolver.publish(f.project, alias.ref, [tenant], published_assets=[asset])
    assert resolver.read_published_asset(tenant, alias.ref, blob.sha256, role="evaluator")
    from podgen.persistence.privacy import withdraw_source

    withdraw_source(f.repo, f.project, f.model.ref, reason="SYNTHETIC audition withdrawal")
    with pytest.raises(AccessDenied):
        resolver.read_published_asset(tenant, alias.ref, blob.sha256, role="evaluator")
