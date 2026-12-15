"""Replay paid conversation turns across addressed operational attempts."""

from dataclasses import dataclass
from uuid import UUID

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import Conflict

from . import model_turns
from .source_tool_recovery import lineage, resume_lineage
from .validation import load_unique_json


@dataclass(frozen=True)
class SavedTurn:
    owner_id: UUID
    row: dict
    receipt: dict


class RecordingRecovery:
    def __init__(self, journal, root):
        self.journal, self.root = journal, root
        self.saved, self.replacements = {}, {}
        if root["parent_invocation_id"] is None:
            return

        attempts = lineage(journal, root)
        start_turn, source_results = resume_lineage(journal, attempts)
        if source_results:
            raise Conflict("recording_recovery_has_source_results")
        first = 0
        for parent, child in zip(attempts, attempts[1:], strict=False):
            replacement = journal.request(child)
            stop = int(replacement["metadata"]["podgen_source_turn"])
            if not first <= stop <= start_turn:
                raise Conflict("recording_recovery_turn_order_changed")
            self.replacements[child["invocation_id"]] = stop, replacement
            self._retain(parent, first, stop)
            first = stop
        if len(self.saved) != start_turn:
            raise Conflict("recording_recovery_prefix_missing")

    def _retain(self, owner, first, stop):
        if first == stop:
            return
        rows = {row["turn_index"]: row for row in model_turns.rows(self.journal, owner)}
        receipts = {
            row["data"]["source_turn_index"]: row
            for row in model_turns.events(self.journal, owner, kinds={"provider_response"})
        }
        for index in range(first, stop):
            row, event = rows.get(index), receipts.get(index)
            if (
                not row
                or row["status"] != "response_completed"
                or not event
                or event["invocation_id"] != str(owner["invocation_id"])
                or event["request_ref"]["record_id"] != str(owner["request_record_id"])
                or event["data"]["source_turn_id"] != str(row["invocation_id"])
                or event["data"]["turn_request_ref"]["record_id"] != str(row["request_record_id"])
                or event["data"]["turn_provider_response_id"] != row["provider_response_id"]
            ):
                raise Conflict("recording_recovery_receipt_owner_mismatch")
            self.saved[index] = SavedTurn(owner["invocation_id"], row, event)

    def owner(self, index):
        saved = self.saved.get(index)
        return saved.owner_id if saved else self.root["invocation_id"]

    def request(self, index, regenerated):
        replacement = self.replacements.get(self.owner(index))
        if replacement is None or index != replacement[0]:
            return regenerated
        _, body = replacement
        original = {key: value for key, value in body.items() if key != "metadata"}
        if original != {key: value for key, value in regenerated.items() if key != "metadata"} or any(
            body["metadata"].get(key) != regenerated["metadata"].get(key)
            for key in ("podgen_recording_role", "podgen_source_turn")
        ):
            raise Conflict("recording_recovery_request_changed")
        return body

    def response(self, index, body):
        saved = self.saved.get(index)
        if saved is None:
            return None
        event, row = saved.receipt, saved.row
        with self.journal.read_operation():
            if self.journal.request(row) != body:
                raise Conflict("recording_recovery_request_changed")
            ref = RuntimeRef(record_kind="tool_execution", record_id=event["_record_id"])
            response = load_unique_json(
                self.journal.read_blob(ref, BlobRef.model_validate(event["response_blob"]))
            )
        if response.get("id") != row["provider_response_id"]:
            raise Conflict("recording_recovery_receipt_owner_mismatch")
        return response
