"""Withdraw a stored object through its owning source."""

from uuid import uuid4

from podgen.domain.contracts.common import CodeProducer
from podgen.persistence.privacy import withdraw_source


def withdraw_blob(repo, project, blob):
    owner = repo.create(
        project,
        "Policy",
        dict(policy_kind="data", rules={"synthetic_owned_blob": blob.model_dump(mode="json")}),
        producer=CodeProducer(
            kind="code", component="synthetic-access-test", build_id="test-only", operation_id=uuid4()
        ),
        operation_id=uuid4(),
    )
    return withdraw_source(repo, project, owner.ref, reason="SYNTHETIC source withdrawal")
