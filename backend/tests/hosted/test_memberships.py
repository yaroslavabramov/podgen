from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import one, query
from podgen.web.identity import memberships, sessions
from podgen.web.identity.access import LoginRequired, authorize_job
from podgen.web.identity.memberships import MemberChange
from podgen.web.store import WebStore

from .support import sign_in, workspace


def test_first_login_is_atomic_across_browsers(database):
    subject = str(uuid4())
    counter = []
    barrier = Barrier(6)

    def provision(tx, project, actor):
        counter.append((project, actor))

    def login(_):
        barrier.wait(timeout=8)
        return sign_in(database, subject=subject, provision=provision)

    with ThreadPoolExecutor(6) as threads:
        secrets = list(threads.map(login, range(6)))
    assert len(counter) == 1
    assert len(set(secrets)) == 6
    profiles = [sessions.describe(database, key) for key in secrets]
    assert len({p["account_id"] for p in profiles}) == 1
    assert {p["workspaces"][0]["project_id"] for p in profiles} == {counter[0][0]}
    assert len({p["csrf_token"] for p in profiles}) == 6
    sessions.logout(database, secrets[0])
    with pytest.raises(LoginRequired):
        sessions.describe(database, secrets[0])
    replacement = sign_in(database, subject=subject, previous=secrets[1])
    with pytest.raises(LoginRequired):
        sessions.describe(database, secrets[1])
    sessions.logout(database, secrets[2], everywhere=True)
    for key in secrets + [replacement]:
        with pytest.raises(LoginRequired):
            sessions.describe(database, key)


def test_failed_provision_leaves_no_account(database):
    subject = str(uuid4())

    def fail(*_):
        raise ValueError("missing_model")

    with pytest.raises(ValueError, match="missing_model"):
        sign_in(database, subject=subject, provision=fail)
    with database.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM web_accounts WHERE subject=:s", s=subject)
    assert sessions.describe(database, sign_in(database, subject=subject))["workspaces"]


def job(store, operation="run"):
    with store.repo.database.transaction() as tx:
        authorize_job(
            tx,
            store.project,
            store.repo.actor_id,
            store.initiator_id,
            operation,
            grant_revision=store.grant_revision,
            lock=True,
        )


def test_grants_cross_tenant_read_write_and_spending(repo):
    db = repo.database
    owner = workspace(db, repo.objects, sign_in(db))
    key = sign_in(db)
    guest = workspace(db, repo.objects, key)
    with pytest.raises(AccessDenied):
        workspace(db, repo.objects, key, owner.project)
    with pytest.raises(AccessDenied):
        WebStore(owner.repo, owner.project).check_access()
    with pytest.raises(PermissionError):
        job(WebStore(owner.repo, owner.project))
    assert guest.project != owner.project
    item = owner.save_show({"name": "Personal"})
    assert guest.episode_rows() == []
    with pytest.raises(AccessDenied):
        guest.show(item["id"])

    def grant(role, rev, spend=False):
        return memberships.change(
            owner, guest.initiator_id, MemberChange(role=role, expected_revision=rev, can_spend=spend)
        )

    assert grant("viewer", 0).revision == grant("viewer", 0).revision == 1
    viewer = workspace(db, repo.objects, key, owner.project)
    assert viewer.show(item["id"]) == item
    with pytest.raises(PermissionError):
        viewer.save_show({"name": "Changed"}, item["id"], 1)
    with pytest.raises(PermissionError):
        memberships.members(viewer)
    with pytest.raises(PermissionError):
        job(viewer, "accept")
    assert grant("editor", 1).revision == 2
    with pytest.raises(AccessDenied):
        viewer.check_access()
    editor = workspace(db, repo.objects, key, owner.project)
    editor.save_show({"name": "Edited"}, item["id"], 1)
    assert owner.show(item["id"])["name"] == "Edited"
    assert owner.save_show({"name": "Personal"}, item["id"]) == item
    with pytest.raises(Conflict):
        editor.save_show({"name": "Personal"}, item["id"])
    job(editor, "accept")
    for op in ("run", "resume", "repair", "preview", "continue_budget", "unknown"):
        with pytest.raises(PermissionError):
            job(editor, op)
    with pytest.raises(Conflict):
        grant("editor", 1, True)
    assert grant("editor", 2, True).revision == 3
    payer = workspace(db, repo.objects, key, owner.project)
    payer.check_access(write=True, spend=True)
    job(payer)
    assert grant(None, 3).revision == 4
    with pytest.raises(AccessDenied):
        payer.episode_rows()
    with pytest.raises(PermissionError):
        job(payer)
    assert grant("editor", 4, True).revision == 5
    with pytest.raises(PermissionError):
        job(payer)
    current = workspace(db, repo.objects, key, owner.project)
    sessions.logout(db, key)
    with pytest.raises(AccessDenied):
        current.check_access()
    job(current)
    with db.read_transaction() as tx:
        assert not one(tx, "SELECT 1 FROM project_members WHERE actor_id=:a", a=current.initiator_id)
        assert (
            one(tx, "SELECT count(*) n FROM web_security_events WHERE project_id=:p", p=owner.project)["n"]
            == 5
        )
        assert (
            one(
                tx,
                """SELECT initiator_id FROM web_show_revisions
            WHERE project_id=:p AND revision=2""",
                p=owner.project,
            )["initiator_id"]
            == current.initiator_id
        )


def test_owner_suspension_expires_sessions_and_outstanding_delegations(repo):
    db = repo.database
    subject = str(uuid4())
    primary = sign_in(db, subject=subject)
    owner = workspace(db, repo.objects, primary)
    second = sign_in(db)
    account = sessions.describe(db, second)["account_id"]
    memberships.change(owner, account, MemberChange(role="editor", can_spend=True, expected_revision=0))
    payer = workspace(db, repo.objects, second, owner.project)

    def suspend(suspended):
        return memberships.suspend(
            db, owner.initiator_id, suspended=suspended, operator="test", reason="support request"
        )

    assert suspend(True)
    assert not suspend(True)
    with pytest.raises(LoginRequired):
        sign_in(db, subject=subject)
    with pytest.raises(AccessDenied):
        payer.episode_rows()
    with pytest.raises(PermissionError):
        job(payer)
    assert suspend(False)
    with pytest.raises(LoginRequired):
        sessions.describe(db, primary)
    with pytest.raises(PermissionError):
        job(payer)
    job(workspace(db, repo.objects, second, owner.project))
    with db.transaction() as tx:
        query(
            tx,
            """UPDATE web_sessions SET created_at=now()-interval '2 hours',expires_at=now()-interval '1 hour'
               WHERE token_hash=:h""",
            h=sessions.fingerprint(second),
        )
    with pytest.raises(LoginRequired):
        sessions.describe(db, second)
    assert sessions.purge_expired(db) > 0
