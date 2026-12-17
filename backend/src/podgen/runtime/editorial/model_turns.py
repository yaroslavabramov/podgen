"""Durable physical turns; the semantic stage and operational attempt lineage do not change."""

from podgen.domain.contracts.common import RuntimeRef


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
        "source_tool_call",
        "source_tool_result",
    }

    def __init__(self, journal, root):
        self.journal = journal
        self.records = events(journal, root, kinds=self.KINDS)

    def of_kind(self, kind):
        return [record for record in self.records if record["event_kind"] == kind]

    def for_call(self, kind, index):
        return [row for row in self.of_kind(kind) if row["data"].get("call_index") == index]

    def appended(self, ref, kind, *, data=None, record=None):
        if kind in self.KINDS:
            self.records.append(
                dict(record if record is not None else self.journal.read(ref), _record_id=ref.record_id)
            )


class TurnJournal:
    def __init__(self, journal, root, index, *, saved=None):
        self.journal, self.root, self.index = journal, root, index
        self.saved = saved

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


def charged(row):
    from .provider_rejections import refused_without_generation

    return row.get("submitted", False) and not refused_without_generation(row)


def usage(journal, root, output_limit):
    return summarize(rows(journal, root), output_limit)


def summarize(turns, output_limit):
    usage = dict(input=0, output=0, known_output=0, unknown=False)
    for row in turns:
        accumulate(usage, row, output_limit)
    return usage


def accumulate(usage, row, output_limit):
    if charged(row):
        output = row.get("output_tokens")
        usage["input"] += row.get("input_tokens") or 0
        usage["output"] += output if output is not None else output_limit
        usage["known_output"] += output or 0
        usage["unknown"] |= output is None
