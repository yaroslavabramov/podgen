"""Memoize only a complete authorization in one read snapshot, never across public calls."""


import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied
from podgen.persistence.access_facts import access_facts
from podgen.persistence.read_authorization import read_operation
from tests.support.read_authorization import diamond


def test_diamond_visits_each_runtime_once_per_public_read(repo, scope):
    project, _ = scope
    root, _, _, nodes = diamond(repo, project)
    fetches = []

    def record(conn, cursor, statement, parameters, context, many):
        if "WITH RECURSIVE runtime_reach" in statement:
            fetches.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", record)
    try:
        for count in (1, 2):
            with read_operation(repo):
                repo.get_runtime(project, root)
                state = repo._read_authorization.get()
                assert len(access_facts(repo, state.transaction).runtimes.rows) == len(nodes)
            assert len(fetches) == count
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", record)


def test_concurrent_withdrawal_uses_one_snapshot_and_next_read_is_fresh(repo, scope, monkeypatch):
    from podgen.persistence.scope import ScopeAccess

    project, _ = scope
    root, leaf, blob, _ = diamond(repo, project, depth=2)
    original = ScopeAccess.runtime
    withdrawn = False

    def revoke_after_leaf(self, tx, project_id, ref):
        nonlocal withdrawn
        result = original(self, tx, project_id, ref)
        if ref == leaf and not withdrawn:
            withdrawn = True
            from tests.authorization_helpers import withdraw_blob

            withdraw_blob(repo, project, blob)
        return result

    monkeypatch.setattr(ScopeAccess, "runtime", revoke_after_leaf)
    with read_operation(repo):
        assert repo.get_runtime(project, root)
        assert withdrawn
        with pytest.raises(AccessDenied):
            repo.get_runtime(project, root)

