"""Research tools inside a writing role: context windows, saved results and structured research requests."""

import json
from collections import defaultdict
from copy import deepcopy
from itertools import count, groupby
from uuid import uuid5

import podgen.runtime.editorial.accounting as accounting
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.runtime.editorial.attempts import resume_lineage
from podgen.runtime.editorial.invocation import edits, sections
from podgen.runtime.editorial.invocation.tools import execute_tool
from podgen.runtime.editorial.invocation.turns import ModelTurns, RoleReply
from podgen.runtime.editorial.journal import from_record, project
from podgen.runtime.models import compaction, web_search
from podgen.runtime.models.read_navigation import ReadingLinks
from podgen.runtime.models.research_binding import structured_call as structured_call
from podgen.runtime.models.research_binding import structured_requests as structured_requests
from podgen.runtime.models.research_cache_layout import mark_turn
from podgen.runtime.models.research_resume import retained_turn
from podgen.runtime.models.research_tools import ResearchTools
from podgen.runtime.requests.source_tool_contract import (
    anchored_research,
    batched,
    quick_search,
    role_definitions,
)
from podgen.writing.prompts.research_runtime import from_manifest as runtime_texts
from podgen.writing.research_materials.fact_navigation import enabled as navigation_enabled


def valid_identifier(value, *, max_bytes):
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    try:
        return len(value.encode("utf-8")) <= max_bytes
    except UnicodeError:
        return False


def parse_tool_calls(response, *, web_search=False):
    output = response.get("output")
    if not isinstance(output, list):
        raise ContractError("provider_output_missing")
    calls = []
    for item in output:
        if not isinstance(item, dict):
            raise ContractError("provider_malformed_output")
        if item.get("type") == "function_call":
            if not all(
                isinstance(item.get(key), str) and item[key] for key in ("call_id", "name", "arguments")
            ):
                raise ContractError("provider_malformed_tool_call")
            if not valid_identifier(item["call_id"], max_bytes=512) or not valid_identifier(
                item["name"], max_bytes=256
            ):
                raise ContractError("provider_malformed_tool_call")
            if item.get("status") not in (None, "completed"):
                raise ContractError("provider_tool_call_incomplete")
            calls.append(item)
        elif item.get("type") == "compaction":
            compaction.validate(item)
        elif item.get("type") == "message":
            if item.get("role") != "assistant" or item.get("status") not in (None, "completed"):
                raise ContractError("provider_malformed_tool_message")
            contents = item.get("content")
            if not isinstance(contents, list) or any(not isinstance(content, dict) for content in contents):
                raise ContractError("provider_malformed_content")
            if any(content.get("type") == "refusal" for content in contents):
                raise ContractError("provider_refused")
        elif item.get("type") == "web_search_call" and web_search:
            # The research loop has already recorded and validated this native output.
            continue
        elif item.get("type") not in ("message", "reasoning"):
            raise ContractError("unexpected_provider_tool_or_output")
    if len({call["call_id"] for call in calls}) != len(calls):
        raise ContractError("duplicate_provider_tool_call_id")
    return calls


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
    def __init__(self, journal, root, *, first=False, request=None):
        self.reading = ReadingLinks(request)
        self.journal, self.root = journal, root
        self.references = defaultdict(list)
        self.calls = {}
        self.call_ids = set()
        self.first_call_by_turn = {}
        self.next_call_index = 0
        self.result_metadata = []
        self.returned_search_passages = {}
        self.shown_search_previews = {}
        from podgen.runtime.editorial.attempts import lineage

        self.web_search_turns = set()
        self.ancestors = lineage(journal, root)
        if first:
            return
        loader = getattr(journal, "event_metadata", None)
        metadata = (
            loader(self.ancestors)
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
        if kind in {"source_tool_call", "source_tool_result"}:
            position, turn = data["call_index"], data.get("turn_index")
            if turn is not None:
                self.first_call_by_turn[turn] = min(self.first_call_by_turn.get(turn, position), position)
            self.next_call_index = max(self.next_call_index, position + 1)
            self.calls[kind, data["call_index"]] = ref
            if kind == "source_tool_result":
                self.reading.remember(data)
                self.result_metadata.append(entry)
                for identity, preview in data.get("shown_search_passages", ()):
                    self.returned_search_passages.setdefault(identity, data["call_index"])
                    self.shown_search_previews.setdefault(preview, data["call_index"])
            self.call_ids.add(data["call_id"])

    def read(self, ref):
        return dict(self.journal.read(ref), _record_id=ref.record_id)

    def of_kind(self, kind):
        return RecordView(self, self.references[kind])

    def for_call(self, kind, index):
        ref = self.calls.get((kind, index))
        return [self.read(ref)] if ref else []

    def call_start(self, turn):
        return self.first_call_by_turn.get(turn, self.next_call_index)


def turn_request(original, conversation, root, index):
    body = deepcopy(dict(original, input=conversation))
    body["metadata"].update(
        podgen_invocation_id=str(uuid5(root["invocation_id"], f"source-turn:{index}")),
        podgen_source_turn=str(index),
    )
    return body


def normal_request(original, conversation, root, index, contract, provider):
    body = turn_request(original, conversation, root, index)
    body["tools"] = role_definitions(contract, root["stage"], provider)
    body["tool_choice"] = "auto"
    body["parallel_tool_calls"] = batched(contract)
    mark_turn(body)
    return body


def resolve_structured(
    requests,
    gateway,
    root,
    proxy,
    contract,
    history,
    conversation,
    response,
    profile,
    call_index,
    step,
    guard,
    *,
    runtime_texts=None,
):
    if runtime_texts is None:
        raise ContractError("research_runtime_instructions_required")

    turn = step["turn_index"]
    calls = [
        structured_call(request, turn, position, anchored=proxy.anchored)
        for position, request in enumerate(requests)
    ]
    results = []
    for request, call in zip(requests, calls, strict=True):
        result = execute_tool(gateway.journal, root, proxy, contract, call, call_index, step, guard, history)
        results.append(dict(request=request, result=result))
        if not any(
            row["data"].get("turn_index") == turn and row["data"].get("request_hash") == digest(request)
            for row in history.of_kind("source_structured_material_request")
        ):
            ref = gateway.journal.event(
                root,
                "source_structured_material_request",
                data=dict(
                    turn_index=turn, request_hash=digest(request), request=request, call_index=call_index
                ),
            )
            history.appended(
                ref,
                "source_structured_material_request",
                data=dict(turn_index=turn, request_hash=digest(request)),
            )
        call_index += 1
    compaction.append(conversation, response, profile.provider)
    conversation.append(
        dict(
            role="user",
            content=[
                dict(
                    type="input_text",
                    text=json.dumps(
                        dict(
                            material_request_resolutions=results,
                            runtime_continuation=runtime_texts["structured"],
                        ),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                )
            ],
        )
    )
    return call_index


def invoke(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot=None):

    journal = gateway.journal
    corpus = gateway.source_corpus

    # The first local start cannot have older receipts. After any interruption
    # restore from the journal. The database enforces one submission per turn.
    fresh = journal.execution.take_first_start(root)
    first = fresh is not None
    with journal.read_operation():
        original, original_record = fresh if first else journal.request_snapshot(root)
        history = ResearchHistory(journal, root, first=first, request=original_record)
        start_turn, prefix_receipts = resume_lineage(
            journal, history.ancestors, receipt_metadata=history.result_metadata
        )
        manifest_snapshot = (
            manifest_snapshot if manifest_snapshot is not None else journal.manifest(root["run_id"])
        )

        search_enabled = quick_search(contract, root["stage"], profile.provider)
        task = original if len(history.ancestors) == 1 else journal.request(history.ancestors[0])
        turns = ModelTurns(
            gateway,
            root,
            profile,
            limits=limits,
            totals=totals,
            guard=guard,
            manifest=manifest_snapshot,
            original_record=original_record,
            first=first,
        )
    contract, editor = edits.prepare(journal, root, task, contract, metadata=history.result_metadata)
    execution_contract = dict(
        contract, definitions=role_definitions(contract, root["stage"], profile.provider)
    )
    proxy = ResearchTools(
        journal,
        root,
        corpus,
        history,
        guard,
        anchored=anchored_research(contract, root["stage"]),
        fact_navigation=navigation_enabled(contract, root["stage"]),
    )

    instructions = runtime_texts(manifest_snapshot)
    sectioned = sections.applies(root["stage"], manifest_snapshot)
    retained = retained_turn(journal, turns.saved, minimum=start_turn)
    first_turn = retained.index if retained else start_turn
    call_index = history.call_start(first_turn) if retained else len(prefix_receipts)
    conversation = deepcopy((retained.body if retained else original)["input"])
    prefix = None
    for index in count(first_turn):
        getattr(guard, "checkpoint", guard)()
        retry_first = bool(root.get("attempt_index", 0) and index == start_turn)
        restoring = retained is not None and index == retained.index
        if restoring:
            body = retained.body
        elif retry_first:
            # Retry the exact refused request, including its compacted input.
            body = turn_request(original, conversation, root, index)
        else:
            body = normal_request(original, conversation, root, index, contract, profile.provider)
        response = turns.invoke(
            index,
            body,
            prefix=prefix,
            retained=(retained.body, retained.record) if restoring else None,
        )
        failed_searches = web_search.record(journal, root, history, response, index) if search_enabled else []
        calls = parse_tool_calls(response, web_search=search_enabled)
        continuation_response = web_search.continuation_response(response, failed_searches)
        prefix = accounting.continuation(body, continuation_response, profile.provider)
        if not calls:
            if failed_searches and not any(item.get("type") == "message" for item in response["output"]):
                compaction.append(conversation, continuation_response, profile.provider)
                continue
            requests = structured_requests(response, index, history)
            if requests:
                call_index = resolve_structured(
                    requests,
                    gateway,
                    root,
                    proxy,
                    execution_contract,
                    history,
                    conversation,
                    continuation_response,
                    profile,
                    call_index,
                    turns.last,
                    guard,
                    runtime_texts=instructions,
                )
                continue
            text = gateway._output_text(root, response, web_search=search_enabled)
            if sectioned:
                conversation, text = sections.advance(body, text)
                if conversation is not None:
                    # Start with the shared brief and all prior prose. Search exchanges
                    # stay in the journal and do not accumulate across chapters.
                    prefix = None
                    continue
            return RoleReply(text, turns.finish(), editor)
        compaction.append(conversation, continuation_response, profile.provider)
        results = execute_calls(
            history, proxy, editor, execution_contract, calls, call_index, turns.last, guard
        )
        for call, result in zip(calls, results, strict=True):
            conversation.append(
                dict(
                    type="function_call_output",
                    call_id=call["call_id"],
                    output=json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    **({"is_error": True} if profile.provider == "anthropic" and "error" in result else {}),
                )
            )
        call_index += len(calls)


def execute_calls(history, proxy, editor, contract, calls, start, step, guard):
    """Commit local edits before crossing an external tool boundary, in provider order."""
    for position, call in enumerate(calls, start):
        if call["call_id"] in history.call_ids and ("source_tool_call", position) not in history.calls:
            raise ContractError("duplicate_provider_tool_call_id")

    def local(item):
        return editor is not None and item[1]["name"] in edits.TOOLS

    for is_edit, group in groupby(enumerate(calls, start), key=local):
        if is_edit:
            yield from edits.execute_batch(history, editor, contract, list(group), step, guard)
        else:
            for position, call in group:
                yield execute_tool(
                    history.journal, history.root, proxy, contract, call, position, step, guard, history
                )
