"""No test commits an installation-wide change."""

from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one, query
from podgen.web.funding import Funding, control


def test_new_spending_is_fenced_and_reopening_is_revision_bound(database):
    # Roll back all changes on exit. Exercise operator and API checks against the same snapshot.
    operator = str(uuid4())
    with database.engine.connect() as tx:
        previous = control.current(tx)
        rev = previous["revision"]
        assert previous["enabled"]

        def change(enabled, revision, reason="Check the provider outage"):
            return control.change(
                tx, enabled=enabled, expected_revision=revision, operator=operator, reason=reason
            )

        with pytest.raises(ContractError, match="operator_and_reason_required"):
            change(False, rev, reason=" ")
        paused = change(False, rev)
        assert paused == dict(enabled=False, revision=rev + 1)
        assert change(False, rev) == paused
        assert control.current(tx) == paused
        # No dependency on the contents of a price or an account when the gate is shut.
        funding = Funding(None)
        with pytest.raises(Conflict, match="new_spending_paused"):
            funding.quote(tx, None)
        with pytest.raises(Conflict, match="new_spending_paused"):
            funding.reserve(tx, None, None)
        with pytest.raises(Conflict, match="spending_control_changed"):
            change(True, rev)
        change(True, rev + 1)
        change(False, rev + 2)
        with pytest.raises(Conflict, match="spending_control_changed"):
            change(True, rev + 1)
        assert not control.current(tx)["enabled"]
        assert (
            one(
                tx,
                """SELECT count(*) n FROM web_security_events
            WHERE operator_name=:name AND event_type='spending_control'""",
                name=operator,
            )["n"]
            == 3
        )


def test_an_admitted_send_and_an_operator_change_are_ordered(database):
    with database.transaction() as first, database.transaction() as second:
        control.require_enabled(first, lock=True)
        control.require_enabled(second, lock=True)
        with pytest.raises(OperationalError) as error, database.transaction() as operator:
            query(operator, "SELECT enabled FROM web_spend_control FOR UPDATE NOWAIT")
        assert error.value.orig.sqlstate == "55P03"
    with database.transaction() as operator:
        assert one(operator, "SELECT enabled FROM web_spend_control FOR UPDATE NOWAIT")["enabled"]
