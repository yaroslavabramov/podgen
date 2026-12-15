"""Read-only evidence and lineage for one physical turn, independent of retry policy."""

from copy import deepcopy
from itertools import batched

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict

from .contracts import RunFailure
from .source_tool_contract import applies, from_manifest


class TurnEvidence:
    """Present one physical turn to existing strict evidence validators, preserving archive references."""

    def __init__(self, journal, root, turn):
        self.journal, self.root = journal, root
        self.turn = dict(root, **turn)
        self.turn.update(attempt_index=0, output_record_id=None)
        self.turn["root_invocation_id"] = root["invocation_id"]
        self._records = {}

    def __getattr__(self, name):
        return getattr(self.journal, name)

    def events(self, row):
        with self.journal.read_operation():
            events = self.journal.events_for_turn(self.root, self.turn["turn_index"])
            return self._selected_events(events)

    def _selected_events(self, events):
        for batch in batched(events, 64):
            refs = [RuntimeRef(record_kind="tool_execution", record_id=event["record_id"]) for event in batch]
            for ref, record in zip(refs, self.journal.read_many(refs), strict=True):
                self._bind_record(ref, deepcopy(record))
        return events

    def _bind_record(self, ref, record):
        if record["data"].get("source_turn_index") != self.turn["turn_index"]:
            raise Conflict("source_tool_turn_evidence_mismatch")
        if (
            record["invocation_id"] != str(self.root["invocation_id"])
            or record["request_ref"]["record_id"] != str(self.root["request_record_id"])
            or record["data"].get("source_turn_id") != str(self.turn["invocation_id"])
            or record["data"].get("turn_request_ref")
            != RuntimeRef(record_kind="tool_execution", record_id=self.turn["request_record_id"]).model_dump(
                mode="json"
            )
        ):
            raise Conflict("source_tool_turn_evidence_mismatch")
        record["invocation_id"] = str(self.turn["invocation_id"])
        record["request_ref"] = record["data"]["turn_request_ref"]
        self._records[ref.record_id] = record

    def read(self, ref):
        return (
            deepcopy(self._records[ref.record_id])
            if ref.record_id in self._records
            else self.journal.read(ref)
        )


def evidence_target(journal, root):
    if root.get("root_invocation_id") is not None or root["operation_kind"] != "role":
        return None
    if not applies(root["stage"], from_manifest(journal.manifest(root["run_id"]))):
        return None
    from podgen.persistence.private_journal.state import turns as load_turns

    turns = load_turns(journal, root)
    if not turns or root.get("output_record_id") is not None:
        raise RunFailure(
            "source_tool_retry_not_eligible", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    turn = turns[-1]
    if turn["status"] != root["status"] or any(t["status"] != "response_completed" for t in turns[:-1]):
        raise RunFailure(
            "source_tool_retry_not_eligible", run_id=root["run_id"], invocation_id=root["invocation_id"]
        )
    view = TurnEvidence(journal, root, turn)
    return view, view.turn


def retry_request(journal, root):
    target = evidence_target(journal, root)
    return journal.request(target[1] if target else root)


def resume_authorization(journal, root):
    target = evidence_target(journal, root)
    if target is None:
        return {}
    turn = target[1]
    return dict(
        source_tool_resume=dict(
            source_root_invocation_id=str(root["invocation_id"]),
            turn_invocation_id=str(turn["invocation_id"]),
            turn_index=turn["turn_index"],
        )
    )


def lineage(journal, root):
    """Operational parents supply receipts only; independent editorial repairs use their own origin."""
    result, seen = [root], {root["invocation_id"]}
    while root["attempt_kind"] in (
        "credit_retry",
        "input_budget_retry",
        "total_input_retry",
        "technical_retry",
    ):
        root = next(
            (
                row
                for row in journal.attempts(root["run_id"], root["stage"])
                if row["invocation_id"] == root["parent_invocation_id"]
            ),
            None,
        )
        if root is None or root["invocation_id"] in seen:
            raise Conflict("source_tool_resume_origin_missing")
        seen.add(root["invocation_id"])
        result.append(root)
    return list(reversed(result))
