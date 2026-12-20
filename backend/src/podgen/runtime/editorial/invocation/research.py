"""Research tools inside a writing role: context windows, saved results and structured research requests."""

import hashlib
import json
from collections import defaultdict
from copy import deepcopy
from functools import partial
from itertools import count
from uuid import uuid5

from jsonschema import Draft202012Validator, ValidationError

import podgen.runtime.editorial.accounting as accounting
from podgen.domain.canonical import digest, load_unique_json
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict, ContractError, RunFailure
from podgen.persistence.private_journal.contracts import operation_id
from podgen.runtime.editorial.attempts import MaterialPending, resume_lineage
from podgen.runtime.editorial.invocation import sections
from podgen.runtime.editorial.invocation.turns import ModelTurns
from podgen.runtime.editorial.journal import from_record, project
from podgen.runtime.models import reading_view, research_window, web_search
from podgen.runtime.models.read_navigation import ReadingLinks, unknown_reference
from podgen.runtime.models.research_binding import structured_call as structured_call
from podgen.runtime.models.research_binding import structured_requests as structured_requests
from podgen.runtime.models.research_cache_layout import mark_turn
from podgen.runtime.models.research_resume import retained_turn
from podgen.runtime.models.research_tools import ResearchTools
from podgen.runtime.models.web_search import context_limit
from podgen.runtime.requests.source_tool_contract import (
    anchored_research,
    batched,
    quick_search,
    role_definitions,
    window_policy,
)
from podgen.writing.prompts.research_runtime import from_manifest as runtime_texts
from podgen.writing.research_materials.fact_navigation import history_enabled as navigation_enabled
from podgen.writing.research_materials.fact_source_mode import KEY


class ResearchContext:
    def __init__(
        self,
        journal,
        root,
        profile,
        original,
        history,
        *,
        runtime_texts,
    ):
        self.runtime_texts = runtime_texts
        self.journal, self.root, self.profile = journal, root, profile
        self.original, self.history = original, history
        self.prefix = None

    def event(self, kind, data, *, reply=None):
        phase = self.publication()
        ref = phase.event(kind, data=data, reply=reply, history=self.history)
        phase.commit()
        return ref

    def publication(self):
        return self.journal.publication(self.root)

    def request(self, body, index, segment_start, *, policy=None, prior_input_items=None):
        size = accounting.input_size(body, self.prefix)
        checkpoint = index > segment_start and research_window.needs_checkpoint(
            body, self.profile, size.window, policy
        )
        result = (
            research_window.checkpoint_request(body, instructions=self.runtime_texts) if checkpoint else body
        )
        if checkpoint:
            size = accounting.input_size(result)
        required = size.window + self.profile.output_limit
        if (
            required > context_limit(result, self.profile)
            and checkpoint
            and policy == research_window.MEASURED
            and prior_input_items is not None
        ):
            # An unexpectedly large result arrived after the previous request fit.
            # Its full exchange stays in the archived segment and remains readable.
            result = research_window.checkpoint_request(
                body, prior_input_items=prior_input_items, instructions=self.runtime_texts
            )
            research_window.preserve_deferred(self, index, result, body["input"][prior_input_items:])
            size = accounting.input_size(result)
            required = size.window + self.profile.output_limit
        if required > context_limit(result, self.profile):
            phase = self.publication()
            phase.event(
                "source_context_unfinished",
                data=dict(turn_index=index, reason="checkpoint_does_not_fit_model_window"),
                history=self.history,
            )
            phase.commit()
            raise RunFailure(
                "research_context_checkpoint_unavailable",
                run_id=self.root["run_id"],
                invocation_id=self.root["invocation_id"],
            )
        return result, checkpoint, size

    def publish(self, conversation, call_index, turn_index):
        saved = self.history.for_call("source_tool_result", call_index)[0]
        if saved["data"]["name"] != "save_working_state" or "error" in saved["data"]["result"]:
            raise ContractError("research_checkpoint_not_saved")
        existing = self.history.context_segment(turn_index + 1)
        if existing:
            return self.history.read(existing.reference)
        phase = self.publication()
        from podgen.runtime.models import research_history_view

        semantic = research_history_view.encoded(research_history_view.conversation(conversation))
        ref = phase.event(
            "source_context_segment",
            data=dict(
                next_turn=turn_index + 1,
                checkpoint_call_index=call_index,
                checkpoint_result_ref=RuntimeRef(
                    record_kind="tool_execution", record_id=saved["_record_id"]
                ).model_dump(mode="json"),
                history_view=research_history_view.VERSION,
                history_blob=phase.blob(semantic.encode()).model_dump(mode="json"),
            ),
            history=self.history,
        )
        phase.commit()
        return self.history.read(ref)

    def restart(self, segment, *, commission=None):
        index = segment["data"]["checkpoint_call_index"]
        saved = self.history.for_call("source_tool_result", index)[0]
        args = saved["data"]["arguments"]
        payload = dict(
            runtime_continuation=dict(
                checkpoint=saved["data"]["result"]["checkpoint"],
                resume_state=args["resume_state"],
                receipt_ids=args["receipt_ids"],
                full_working_state=dict(tool="read_work_history", kind="tool_result", index=index, page=1),
                archived_conversations=dict(tool="list_work_history", offset=0),
            )
        )
        return deepcopy(commission if commission is not None else self.original["input"]) + [
            dict(
                role="user",
                content=[
                    dict(
                        type="input_text", text=json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                    )
                ],
            )
        ]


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


def execute_tool(journal, root, corpus, contract, call, index, step, guard, history):
    turn = step["turn_index"]
    page_size = contract.get("default_read_chars", 2400)
    saved = history.for_call("source_tool_result", index)
    if saved:
        data = saved[0]["data"]
        if (
            data["call_id"] != call["call_id"]
            or data["name"] != call["name"]
            or data["raw_arguments"] != call["arguments"]
        ):
            raise Conflict("source_tool_call_changed")
        projection = getattr(corpus, "model_result", None)
        visible, _ = reading_view.project(data["name"], data["result"], index, page_size)
        return projection(data["name"], visible) if projection else visible
    try:
        arguments = load_unique_json(call["arguments"])
    except ValueError:
        arguments = None
    data = dict(
        turn_index=turn,
        call_index=index,
        read_id=f"E{index + 1}",
        call_id=call["call_id"],
        name=call["name"],
        raw_arguments=call["arguments"],
        arguments=arguments,
    )
    provider_ref = RuntimeRef(record_kind="tool_execution", record_id=step["response_record_id"])
    data.update(
        provider_response_ref=provider_ref.model_dump(mode="json"),
        arguments_hash=hashlib.sha256(call["arguments"].encode()).hexdigest(),
    )
    intents = history.for_call("source_tool_call", index)
    durable_intent = call["name"] in ("request_source", "request_research", "save_working_state")
    if not intents and durable_intent:
        phase = journal.publication(root)

        phase.turn_index = turn
        phase.kind = "tool_intent"
        phase.operation_id = operation_id(
            phase.step_id, "tool", str(provider_ref.record_id), call["call_id"], data["arguments_hash"]
        )
        phase.event("source_tool_call", data=data, history=history)
        phase.commit(guard=guard)
    elif intents:
        if intents[0]["data"] != data:
            raise Conflict("source_tool_call_changed")
    resolved = None
    definition = next((tool for tool in contract["definitions"] if tool.get("name") == call["name"]), None)
    if definition is None:
        result = dict(error="unknown_source_tool")
    else:
        try:
            Draft202012Validator(definition["parameters"]).validate(arguments)
        except ValidationError:
            result = dict(error="invalid_source_tool_arguments")
        else:
            execute = corpus.execute
            if intents or not durable_intent:
                guarded = getattr(corpus, "execute_guarded", None)
                if guarded is None:
                    guard()
                else:
                    execute = partial(guarded, guard=guard)
            from podgen.retrieval import RetrievalUnavailable

            try:
                resolved = history.reading.resolve(call["name"], arguments, turn)
                result = (
                    unknown_reference(call["name"])
                    if resolved is None
                    else execute(
                        "search_sources" if call["name"] == "continue_search" else call["name"],
                        resolved,
                        read_id=data["read_id"],
                        max_read_chars=contract.get("max_read_chars", 2400),
                        **(
                            {"default_read_chars": contract["default_read_chars"]}
                            if "default_read_chars" in contract
                            else {}
                        ),
                    )
                )
            except RetrievalUnavailable as error:
                # Keep the physical response and unfinished tool intent resumable; never re-submit it.
                journal.event(root, "source_search_unavailable", data=dict(call_index=index, code=str(error)))
                raise RunFailure(
                    str(error), run_id=root["run_id"], invocation_id=root["invocation_id"]
                ) from None
            except (AccessDenied, Conflict):
                raise
            except ContractError as error:
                # Our own tool code failed, not the model: keep the saved response and the unfinished
                # call resumable, so a corrected rerun executes only this call again.
                journal.event(
                    root, "source_tool_execution_failed", data=dict(call_index=index, code=error.code)
                )
                raise RunFailure(
                    error.code, run_id=root["run_id"], invocation_id=root["invocation_id"]
                ) from None

    if (
        isinstance(result, dict)
        and result.get("status") == "pending"
        and call["name"] in ("request_source", "request_research")
    ):
        from podgen.runtime.models.tool_result_publication import bind_material_result

        # A prepared handoff introduces immutable child refs. Bind them before
        # its private checkpoint; capture never depends on dispatch permission.
        bind_material_result(journal, root, call["name"], result)
        journal.event(root, "source_material_pending", data=dict(data, result=result))
        raise MaterialPending(root, result)
    if not isinstance(result, dict):
        raise ContractError("invalid_source_tool_result")
    if "passage" in result and (
        "error" in result
        or call["name"] != "read_source"
        or result["passage"].get("read_id") != data["read_id"]
    ):
        raise ContractError("source_tool_read_binding_mismatch")
    if "material_passage" in result and (
        "error" in result
        or call["name"] not in ("read_material", "read_research_result")
        or result["material_passage"].get("read_id") != "R" + data["read_id"].removeprefix("E")
    ):
        raise ContractError("material_tool_read_binding_mismatch")
    diagnostics = getattr(corpus, "last_search_diagnostics", None) if resolved is not None else None
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    from podgen.runtime.models.tool_result_publication import prepare_result

    visible, links = reading_view.project(call["name"], result, index, page_size, search=resolved)
    phase, _ = prepare_result(
        journal,
        root,
        data,
        result,
        history=history,
        diagnostics=diagnostics,
        reading_links=links,
        record_call=not durable_intent and not intents,
        search_delivery=getattr(corpus, "last_search_delivery", None) if resolved is not None else None,
    )
    phase.commit()
    projection = getattr(corpus, "model_result", None)
    return projection(call["name"], visible) if projection else visible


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
        self.receipts = set()
        self.call_ids = set()
        self.first_call_by_turn = {}
        self.next_call_index = 0
        self.result_metadata = []
        self.entries = []
        self.returned_search_passages = {}
        self.shown_search_previews = {}
        from podgen.runtime.editorial.attempts import lineage

        self.segments = {}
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
                self.reading.remember(data)
                self.result_metadata.append(entry)
                self.entries.append(("tool_result", data["call_index"]))
                for identity, preview in data.get("shown_search_passages", ()):
                    self.returned_search_passages.setdefault(identity, data["call_index"])
                    self.shown_search_previews.setdefault(preview, data["call_index"])
            self.call_ids.add(data["call_id"])
            self.receipts.update(entry.receipt_ids)

    def context_segment(self, next_turn):
        return self.segments.get(next_turn)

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
    mark_turn(body)
    return body


def append_response(conversation, response, provider):
    if provider == "anthropic":
        conversation.append(dict(type="anthropic_assistant", content=deepcopy(response["anthropic_content"])))
    else:
        conversation.extend(deepcopy(response["output"]))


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
    append_response(conversation, response, profile.provider)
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


# A model that garbles a state save gets the refusal back this many times before the role stops.
REFUSED_SAVE_RETRIES = 2


def _refused_saves(history, last):
    """Consecutive refused state saves ending at this call, counted in the journal so a resumed role agrees."""
    count_ = 0
    while last - count_ >= 0:
        rows = history.for_call("source_tool_result", last - count_)
        data = rows[0]["data"] if rows else None
        if not data or data["name"] != "save_working_state" or "error" not in data["result"]:
            break
        count_ += 1
    return count_


def invoke(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot=None):
    return _invoke(
        gateway,
        root,
        profile,
        contract,
        limits=limits,
        totals=totals,
        guard=guard,
        manifest_snapshot=manifest_snapshot,
    )


def _invoke(gateway, root, profile, contract, *, limits, totals, guard, manifest_snapshot=None):

    journal = gateway.journal
    corpus = gateway.source_corpus

    if contract.get(KEY) != getattr(corpus, "fact_input_mode", None):
        raise ContractError("fact_review_corpus_mode_mismatch")
    if contract.get(KEY) is not None and root["stage"] != "fact-review":
        raise ContractError("fact_source_only_requires_initial_fact_review")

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

    context = ResearchContext(
        journal,
        root,
        profile,
        task,
        history,
        runtime_texts=runtime_texts(manifest_snapshot),
    )
    sectioned = sections.applies(root["stage"], manifest_snapshot)
    segment = history.latest("source_context_segment")
    segment_start = segment["data"]["next_turn"] if segment else 0
    call_index = segment["data"]["checkpoint_call_index"] + 1 if segment else 0
    if (prefix_receipts or start_turn) and not (
        segment
        and segment["invocation_id"] == str(root["invocation_id"])
        and segment["data"]["next_turn"] > start_turn
    ):
        segment_start = start_turn
        call_index = len(prefix_receipts)
        restart_original = True
    else:
        restart_original = segment is None
    retained = retained_turn(journal, turns.saved, minimum=segment_start)
    if retained:
        conversation = deepcopy(retained.body["input"])
        call_index = history.call_start(retained.index)
    elif restart_original:
        conversation = deepcopy(original["input"])
    else:
        # A checkpoint can belong to a later section than the initial commission.
        commission = None
        if sectioned:
            checkpoint = journal.request(turns.saved[segment_start - 1])
            commission = checkpoint["input"][:1]
        conversation = context.restart(segment, commission=commission)
    policy = window_policy(contract, root["stage"])
    prior_input_items = None
    for index in count(retained.index if retained else segment_start):
        getattr(guard, "checkpoint", guard)()
        retry_first = bool(root.get("attempt_index", 0) and index == start_turn)
        restoring = retained is not None and index == retained.index
        estimate = None
        if restoring:
            # The paid turn's complete request, including a checkpoint directive
            # or deferred exchange, is immutable. Do not choose its context again.
            body = deepcopy(retained.body)
            checkpoint_requested = [tool.get("name") for tool in body["tools"]] == ["save_working_state"]
        elif retry_first:
            body = turn_request(original, conversation, root, index)
            # Authorization binds this exact unsent/refused physical request.
            # Do not reinterpret its already selected context/checkpoint mode.
            checkpoint_requested = [tool.get("name") for tool in body["tools"]] == ["save_working_state"]
        else:
            body = normal_request(original, conversation, root, index, contract, profile.provider)
            full_input = body["input"]
            body, checkpoint_requested, estimate = context.request(
                body, index, segment_start, policy=policy, prior_input_items=prior_input_items
            )
        prior_input_items = len(body["input"])
        response = turns.invoke(
            index,
            body,
            estimated_input=estimate,
            retained=(retained.body, retained.record) if restoring else None,
        )
        failed_searches = web_search.record(journal, root, history, response, index) if search_enabled else []
        calls = parse_tool_calls(response, web_search=search_enabled)
        continuation_response = web_search.continuation_response(response, failed_searches)
        # Only ordinary Responses turns append the exact output under unchanged
        # tools. A checkpoint replaces the conversation, even on cold resume.
        context.prefix = (
            research_window.TurnPrefix.from_turn(body, response)
            if profile.provider == "openai" and not search_enabled and not checkpoint_requested
            else None
        )
        if not calls:
            if checkpoint_requested:
                context.event(
                    "source_context_unfinished", dict(turn_index=index, reason="checkpoint_not_returned")
                )
                raise RunFailure(
                    "research_context_checkpoint_missing",
                    run_id=root["run_id"],
                    invocation_id=root["invocation_id"],
                )
            if failed_searches and not any(item.get("type") == "message" for item in response["output"]):
                append_response(conversation, continuation_response, profile.provider)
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
                    runtime_texts=context.runtime_texts,
                )
                continue
            text = gateway._output_text(root, response, web_search=search_enabled)
            if sectioned:
                conversation, text = sections.advance(body, text)
                if conversation is not None:
                    # Start with the shared brief and all prior prose. Search exchanges
                    # stay in the journal and do not accumulate across chapters.
                    context.prefix = None
                    prior_input_items = None
                    segment_start = index + 1
                    continue
            return text, turns.finish()
        checkpoints = [call for call in calls if call["name"] == "save_working_state"]
        # A batch may close with one state save after its reads; otherwise the save stands alone.
        alone = len(calls) == 1 or batched(execution_contract) and calls[-1] in checkpoints
        if checkpoints and (len(checkpoints) != 1 or not alone) or checkpoint_requested and not checkpoints:
            raise ContractError("research_checkpoint_requires_one_state_call")
        if checkpoint_requested:
            # Archive the complete exchange even when the state-saving request
            # had to defer a large tool result. A retry already has its directive.
            conversation = (
                research_window.retry_checkpoint_input(context, index, body)
                if retry_first or restoring
                else [*full_input, body["input"][-1]]
            )
        append_response(conversation, continuation_response, profile.provider)
        for call in calls:
            if call["call_id"] in history.call_ids and ("source_tool_call", call_index) not in history.calls:
                raise ContractError("duplicate_provider_tool_call_id")
            result = execute_tool(
                journal, root, proxy, execution_contract, call, call_index, turns.last, guard, history
            )
            conversation.append(
                dict(
                    type="function_call_output",
                    call_id=call["call_id"],
                    output=json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    **({"is_error": True} if profile.provider == "anthropic" and "error" in result else {}),
                )
            )
            call_index += 1
        if checkpoints:
            if "error" in result:
                # A refused save is a tool error like any other: the model sees it and saves again.
                if _refused_saves(history, call_index - 1) > REFUSED_SAVE_RETRIES:
                    raise RunFailure(
                        "research_context_checkpoint_invalid",
                        run_id=root["run_id"],
                        invocation_id=root["invocation_id"],
                    )
                # The repeated request carries the whole exchange; it is never deferred a second time.
                prior_input_items = None
                continue
            segment = context.publish(conversation, call_index - 1, index)
            context.prefix = None
            conversation = context.restart(segment, commission=body["input"][:1] if sectioned else None)
            segment_start = index + 1
