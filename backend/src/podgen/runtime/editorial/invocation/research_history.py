"""Keep receipt references in memory; load full historical results only when requested."""

from collections import defaultdict

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.editorial.history_metadata import from_record, project


class RecordView:
    def __init__(self, history, references):
        self.history, self.references = history, references

    def __len__(self):
        return len(self.references)

    def __iter__(self):
        return (self.history.read(ref) for ref in self.references)

    def __reversed__(self):
        return (self.history.read(ref) for ref in reversed(self.references))

    def __getitem__(self, index):
        if isinstance(index, slice):
            return RecordView(self.history, self.references[index])
        return self.history.read(self.references[index])


class ResearchHistory:
    def __init__(self, journal, root, *, first=False):
        self.journal, self.root = journal, root
        self.references = defaultdict(list)
        self.calls = {}
        self.receipts = set()
        self.call_ids = set()
        self.first_call_by_turn = {}
        self.next_call_index = 0
        self.result_metadata = []
        self.entries = []
        self.returned_search_passages = {}
        self.shown_search_previews = {}
        from podgen.runtime.editorial.source_tool_recovery import lineage

        self.segments = {}
        self.submitted = set()
        self.responses = {}
        self.web_search_turns = set()
        self.ancestors = lineage(journal, root)
        if first:
            return
        loader = getattr(journal, "event_metadata", None)
        metadata = (
            loader(self.ancestors, resume=root["invocation_id"])
            if loader is not None
            else (
                from_record(
                    RuntimeRef(record_kind="tool_execution", record_id=event["record_id"]),
                    journal.read(RuntimeRef(record_kind="tool_execution", record_id=event["record_id"])),
                )
                for ancestor in self.ancestors
                for event in journal.events(ancestor)
            )
        )
        for entry in metadata:
            self._index(entry)

    def appended(self, ref, kind, *, data=None, record=None):
        entry = (
            from_record(ref, self.journal.read(ref))
            if data is None
            else project(ref, kind, self.root["invocation_id"], data)
        )
        self._index(entry)

    def _index(self, entry):
        ref, kind, data = entry.reference, entry.kind, entry.data
        self.references[kind].append(ref)
        if kind == "source_web_search":
            self.web_search_turns.add(data["turn_index"])
        elif kind == "submit_intent" and "source_turn_index" in data:
            self.submitted.add(data["source_turn_index"])
        elif kind == "provider_response" and "source_turn_index" in data:
            self.responses[data["source_turn_index"]] = ref
        elif kind == "source_context_segment":
            self.segments.setdefault(data["next_turn"], entry)
            self.entries.append(("conversation", len(self.references[kind]) - 1))
        if kind in {"source_tool_call", "source_tool_result"}:
            position, turn = data["call_index"], data.get("turn_index")
            if turn is not None:
                self.first_call_by_turn[turn] = min(self.first_call_by_turn.get(turn, position), position)
            self.next_call_index = max(self.next_call_index, position + 1)
            self.calls[kind, data["call_index"]] = ref
            if kind == "source_tool_result":
                self.result_metadata.append(entry)
                self.entries.append(("tool_result", data["call_index"]))
                for identity, preview in data.get("shown_search_passages", ()):
                    self.returned_search_passages.setdefault(identity, data["call_index"])
                    self.shown_search_previews.setdefault(preview, data["call_index"])
            self.call_ids.add(data["call_id"])
            self.receipts.update(entry.receipt_ids)

    def context_segment(self, next_turn):
        return self.segments.get(next_turn)

    def is_submitted(self, index):
        return index in self.submitted

    def submitted_turns(self):
        return frozenset(self.submitted)

    def response_ref(self, turn_index):
        return self.responses.get(turn_index)

    def provider_response(self, turn_index):
        ref = self.response_ref(turn_index)
        return self.read(ref) if ref is not None else None

    def read(self, ref):
        return dict(self.journal.read(ref), _record_id=ref.record_id)

    def of_kind(self, kind):
        return RecordView(self, self.references[kind])

    def for_call(self, kind, index):
        ref = self.calls.get((kind, index))
        return [self.read(ref)] if ref else []

    def call_start(self, turn):
        return self.first_call_by_turn.get(turn, self.next_call_index)

    def latest(self, kind):
        refs = self.references[kind]
        return self.read(refs[-1]) if refs else None
