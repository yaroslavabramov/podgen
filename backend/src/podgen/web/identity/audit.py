"""Immutable security and user-action history, in the same transaction as the action."""

from uuid import uuid4

from podgen.domain.errors import ContractError
from podgen.persistence.database import json_text, query


def record(tx, store, event, subject, **details):
    if store.hosted:
        query(
            tx,
            """INSERT INTO web_security_events
            (event_id,project_id,initiator_id,event_type,subject_id,details)
            VALUES(:id,:p,:account,:event,:subject,CAST(:details AS jsonb))""",
            id=uuid4(),
            p=store.project,
            account=store.initiator_id,
            event=event,
            subject=subject,
            details=json_text(details),
        )


def check_operator(operator, reason):
    if not operator.strip() or not reason.strip() or len(operator) > 128 or len(reason) > 1000:
        raise ContractError("operator_and_reason_required")
