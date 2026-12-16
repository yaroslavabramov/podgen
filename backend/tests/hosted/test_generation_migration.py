"""A real upgrade preserves dispatched requests without retaining live billing dependencies."""

from uuid import uuid4

from sqlalchemy import text

from podgen.web.service.status import database_ready
from tests.support.migrations import migration_database  # noqa: F401


def test_upgrade_preserves_dispatch_and_isolates_history(migration_database):  # noqa: F811
    database, migrate = migration_database
    migrate("0057_queue_notifications")
    assert not database_ready(database)
    ids = {name: uuid4() for name in ("project", "actor", "owner", "target", "admission", "command")}
    with database.transaction() as tx:
        for insert in (
            "INSERT INTO projects(project_id,namespace_kind) VALUES(:project,'tenant')",
            "INSERT INTO project_members VALUES(:project,:actor,'owner')",
            "INSERT INTO web_accounts VALUES(:owner,'issuer','sub')",
            "INSERT INTO web_workspaces VALUES(:project,:actor,:owner)",
            "INSERT INTO web_memberships VALUES(:project,:owner,'owner',TRUE)",
            "INSERT INTO web_credit_accounts(project_id,balance) VALUES(:project,100)",
            "INSERT INTO web_purchases VALUES(:project,'purchase',:target,'episode','v',1,1,'held',:admission)",
            """INSERT INTO web_spend_admissions VALUES(
                :project,:admission,'purchase',:owner,1,'run',:command,'hash','{}','{}')""",
            """INSERT INTO web_provider_dispatches VALUES(
                :project,'model_submit','request',:admission,1)""",
        ):
            tx.execute(text(insert), ids)
    migrate("head")
    assert database_ready(database)
    with database.transaction() as tx:
        assert tx.execute(text("SELECT * FROM web_generation_requests")).one() == (
            ids["project"],
            ids["target"],
            ids["command"],
            "model_submit",
            "request",
        )
        assert tx.execute(text("SELECT to_regclass('web_purchases')")).scalar() is None
        assert (
            tx.execute(text("SELECT balance FROM podgen_legacy_billing.web_credit_accounts")).scalar() == 100
        )
        assert not tx.execute(
            text("""
            SELECT 1 FROM pg_constraint
            WHERE connamespace = 'podgen_legacy_billing'::regnamespace AND contype='f'
            AND confrelid IN ('web_workspaces'::regclass,'web_memberships'::regclass)
        """)
        ).first()
