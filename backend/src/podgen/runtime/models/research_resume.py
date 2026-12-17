"""Restore one retained paid turn, rather than re-executing its completed prefix."""

from dataclasses import dataclass

from podgen.domain.errors import Conflict


@dataclass(frozen=True)
class RetainedTurn:
    index: int
    body: dict
    record: dict


def retained_turn(journal, saved, *, minimum):
    candidates = [
        index for index, row in saved.items() if index >= minimum and row["status"] == "response_completed"
    ]
    if not candidates:
        return None
    index = max(candidates)
    row = saved[index]
    body, record = journal.request_snapshot(row)
    metadata = body.get("metadata", {})
    if metadata.get("podgen_source_turn") != str(index) or metadata.get("podgen_invocation_id") != str(
        row["invocation_id"]
    ):
        raise Conflict("research_resume_request_owner_mismatch")
    return RetainedTurn(index, body, record)
