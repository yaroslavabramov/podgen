"""Shared catalog test inputs and helpers."""

from uuid import uuid4

import pytest

from podgen.persistence.database import query
from tests.factories import Factory


@pytest.fixture
def catalog(repo, scope, producer):
    tenant, episode = scope
    project = uuid4()
    with repo.database.transaction() as tx:
        query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'catalog')", p=project)
        query(tx, "INSERT INTO project_members VALUES(:p,:a,'operator')", p=project, a=repo.actor_id)
        query(tx, "INSERT INTO episodes VALUES(:p,:e)", p=project, e=episode)
    factory = Factory(repo, project, episode, producer).setup()
    return factory, tenant
