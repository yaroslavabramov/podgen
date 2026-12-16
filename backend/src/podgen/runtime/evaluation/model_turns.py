"""Durable physical turns; the semantic stage and operational attempt lineage do not change."""

from contextlib import nullcontext

from podgen.domain.contracts.common import BlobRef, RuntimeRef


def rows(journal, root):
    from podgen.persistence.private_journal.state import turns

    return turns(journal, root)


def events(journal, root, *, kinds=None):
    references = [
        RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])
        for event in journal.events(root)
        if kinds is None or event["event_kind"] in kinds
    ]
    records = []
    with journal.read_operation():
        for offset in range(0, len(references), 64):
            batch = references[offset : offset + 64]
            records.extend(
                dict(record, _record_id=ref.record_id)
                for ref, record in zip(batch, journal.read_many(batch), strict=True)
            )
    return records


class EventHistory:
    """Invocation-local immutable event cache; each relevant receipt is loaded at most once."""

    KINDS = {
        "submit_intent",
        "provider_response",
        "source_tool_call",
        "source_tool_result",
        "source_tools_final_response",
    }

    def __init__(self, journal, root):
        self.journal = journal
        self.records = events(journal, root, kinds=self.KINDS)
        self.submitted = {
            record["data"]["source_turn_index"]
            for record in self.records
            if record["event_kind"] == "submit_intent" and "source_turn_index" in record["data"]
        }

    def provider_response(self, turn_index):
        return next(
            (
                row
                for row in reversed(self.records)
                if row["event_kind"] == "provider_response"
                and row["data"].get("source_turn_index") == turn_index
            ),
            None,
        )

    def response_ref(self, turn_index):
        row = self.provider_response(turn_index)
        if row:
            return RuntimeRef(record_kind="tool_execution", record_id=row["_record_id"])
        return None

    def of_kind(self, kind):
        return [record for record in self.records if record["event_kind"] == kind]

    def is_submitted(self, index):
        return index in self.submitted

    def submitted_turns(self):
        return frozenset(self.submitted)

    def for_call(self, kind, index):
        return [row for row in self.of_kind(kind) if row["data"].get("call_index") == index]

    def appended(self, ref, kind, *, data=None, record=None):
        if kind == "submit_intent" and data is not None and "source_turn_index" in data:
            self.submitted.add(data["source_turn_index"])
        if kind in self.KINDS:
            self.records.append(
                dict(record if record is not None else self.journal.read(ref), _record_id=ref.record_id)
            )


class TurnJournal:
    def __init__(self, journal, root, index, *, history=None, ledger=None):
        self.journal, self.root, self.index = journal, root, index
        self.history, self.ledger = history, ledger

    def __getattr__(self, name):
        return getattr(self.journal, name)

    def _row(self, tx=None):
        from podgen.persistence.private_journal.state import turn

        value = turn(self.journal, self.root, self.index)
        if value is None:
            return None
        from .physical_turn import invocation

        return invocation(self.root, value)

    def prepare(self, body):
        turn, phase, _ = self.stage_prepare(body)
        if phase is not None:
            phase.commit()
        return turn

    def stage_prepare(self, body, **options):
        from .turn_preparation import stage_prepare

        return stage_prepare(self, body, **options)

    def publication(self, invocation):
        from .publication import Publication

        return Publication(self, invocation)

    def transition(self, invocation, status, **fields):
        phase = self.publication(invocation)
        phase.transition(status, **fields)
        return phase.commit()

    def event_binding(self, invocation, data):
        value = dict(data or {})
        provider = value.pop("provider_response_id", None)
        if provider:
            value["turn_provider_response_id"] = provider
        value.update(
            source_turn_index=self.index,
            source_turn_id=str(invocation["invocation_id"]),
            turn_request_ref=RuntimeRef(
                record_kind="tool_execution", record_id=invocation["request_record_id"]
            ).model_dump(mode="json"),
        )
        return self.root, value

    def event(self, invocation, kind, *, reply=None, data=None):
        phase = self.publication(invocation)
        ref = phase.event(kind, reply=reply, data=data)
        phase.commit()
        return ref

    def last_response(self, invocation):
        with self.journal.read_operation():
            if self.history is not None:
                record = self.history.provider_response(self.index)
            else:
                records = events(self.journal, self.root, kinds={"provider_response"})
                record = next(
                    (r for r in reversed(records) if r["data"].get("source_turn_index") == self.index), None
                )
            if record is None:
                return None
            ref = RuntimeRef(record_kind="tool_execution", record_id=record["_record_id"])
            return self.journal.read_blob(ref, BlobRef.model_validate(record["response_blob"]))


def _submitted(journal, root, history):
    if history is not None:
        if hasattr(history, "submitted_turns"):
            return history.submitted_turns()
        return {
            record["data"]["source_turn_index"]
            for record in history.of_kind("submit_intent")
            if "source_turn_index" in record["data"]
        }
    # Legacy event rows and private archive views project the same immutable
    # turn index at publication. Authorize each receipt without reading its body.
    intents = [event for event in journal.events(root) if event["event_kind"] == "submit_intent"]
    journal.authorize_many(
        [RuntimeRef(record_kind="tool_execution", record_id=event["record_id"]) for event in intents]
    )
    return {event["source_turn_index"] for event in intents if event["source_turn_index"] is not None}


def charged_rows(journal, root, *, history=None, all_rows=None):
    with journal.read_operation() if history is None else nullcontext():
        all_rows = rows(journal, root) if all_rows is None else all_rows
        submitted = _submitted(journal, root, history)
    charged = []
    for row in all_rows:
        if row["turn_index"] not in submitted:
            continue
        if row["status"] == "failed" and row["provider_response_id"] is None:
            from .contracts import RunFailure
            from .credit_recovery import refusal_evidence
            from .turn_evidence import TurnEvidence

            view = TurnEvidence(journal, root, row)
            try:
                refusal_evidence(view, view.turn)
            except RunFailure:
                from .schema_refusal import evidence as schema_refusal

                if schema_refusal(view, view.turn) is not None:
                    continue
            else:
                continue
        charged.append(row)
    return charged


def usage(journal, root, output_limit, *, history=None):
    charged = charged_rows(journal, root, history=history)
    return dict(
        input=sum(row["input_tokens"] or 0 for row in charged),
        output=sum(
            row["output_tokens"] if row["output_tokens"] is not None else output_limit for row in charged
        ),
        known_output=sum(row["output_tokens"] or 0 for row in charged),
        unknown=any(row["output_tokens"] is None for row in charged),
    )


def aggregate(journal, root, value, status):
    # Aggregate accounting is a private head projection, never a legacy root UPDATE.
    return value
