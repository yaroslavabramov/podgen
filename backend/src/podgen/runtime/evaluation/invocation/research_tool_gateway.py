"""Unbounded semantic research task over durable counted turns and explicit model windows."""

import json
from copy import deepcopy
from itertools import count

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError, RunFailure
from podgen.runtime.evaluation import model_turns
from podgen.runtime.evaluation.invocation.research_context import ResearchContext
from podgen.runtime.evaluation.invocation.research_continuation import (
    append_response,
    resolve_structured,
    structured_requests,
)
from podgen.runtime.evaluation.invocation.research_history import ResearchHistory
from podgen.runtime.evaluation.invocation.research_turn_request import normal_request, turn_request
from podgen.runtime.evaluation.invocation.tool_execution import account_usage, execute_tool, parse_tool_calls
from podgen.runtime.evaluation.source_tool_contract import (
    anchored_research,
    quick_search,
    role_definitions,
    window_policy,
)
from podgen.runtime.models import research_window, web_search
from podgen.runtime.models.contracts import WireReply
from podgen.runtime.models.research_resume import retained_turn
from podgen.runtime.models.research_tools import ResearchTools
from podgen.runtime.models.search_argument_errors import KEY as SEARCH_ARGUMENT_KEY
from podgen.writing.research_materials.fact_navigation import history_enabled as navigation_enabled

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
    with gateway.journal.runtime_graph():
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
    from podgen.runtime.evaluation.source_tool_contract import batched

    journal = gateway.journal
    if root["status"] in {"failed", "validation_failed", "outcome_unknown"}:
        gateway._fail(root, "invocation_requires_new_attempt_or_reconciliation", status=root["status"])
    corpus = gateway.source_corpus
    if corpus is None:
        raise ContractError("source_tool_corpus_missing")
    from podgen.writing.research_materials.fact_source_mode import KEY

    if contract.get(KEY) != getattr(corpus, "fact_input_mode", None):
        raise ContractError("fact_review_corpus_mode_mismatch")
    if contract.get(KEY) is not None and root["stage"] != "fact-review":
        raise ContractError("fact_source_only_requires_initial_fact_review")
    from podgen.runtime.evaluation.source_tool_recovery import resume_lineage, turn_input_policy

    # The first local start cannot have older receipts. After any interruption
    # restore from the journal. The intent CAS still precedes provider dispatch.
    fresh = journal.execution.take_first_start(root)
    first = fresh is not None
    with journal.read_operation():
        history = ResearchHistory(journal, root, first=first)
        start_turn, prefix_receipts = resume_lineage(
            journal, history.ancestors, receipt_metadata=history.result_metadata
        )
        manifest_snapshot = (
            manifest_snapshot if manifest_snapshot is not None else journal.manifest(root["run_id"])
        )
        input_policy = turn_input_policy(
            journal, root, manifest=manifest_snapshot, ancestors=history.ancestors
        )
        from podgen.runtime.evaluation.turn_ledger import TurnLedger

        ledger = TurnLedger(journal, root, profile.output_limit, history, first=first)
        search_enabled = quick_search(contract, root["stage"], profile.provider)
        search_version = contract.get(web_search.KEY, web_search.LEGACY)
        final = history.latest("source_tools_final_response")
        if final:
            from podgen.domain.contracts.common import BlobRef

            ref = RuntimeRef(record_kind="tool_execution", record_id=final["_record_id"])
            response = json.loads(journal.read_blob(ref, BlobRef.model_validate(final["response_blob"])))
            usage = ledger.usage()
        else:
            original, original_record = fresh if first else journal.request_snapshot(root)
            task = original if len(history.ancestors) == 1 else journal.request(history.ancestors[0])
    if final:
        journal.transition(
            root,
            "response_completed",
            provider_id=response["id"],
            input_tokens=usage["input"],
            output_tokens=None if usage["unknown"] else usage["known_output"],
        )
        return gateway._output_text(root, response, web_search=search_enabled)
    execution_contract = dict(
        contract, definitions=role_definitions(contract, root["stage"], profile.provider)
    )
    proxy = ResearchTools(
        journal,
        root,
        corpus,
        history,
        guard,
        history_view=contract.get("history_view"),
        anchored=anchored_research(contract, root["stage"]),
        search_argument_policy=(
            contract.get(SEARCH_ARGUMENT_KEY) if anchored_research(contract, root["stage"]) else None
        ),
        fact_navigation=navigation_enabled(contract, root["stage"]),
    )
    from podgen.writing.prompts.research_runtime import from_manifest as runtime_texts

    context = ResearchContext(
        gateway,
        root,
        profile,
        task,
        history,
        guard,
        original_record=original_record,
        history_view=contract.get("history_view"),
        runtime_texts=runtime_texts(manifest_snapshot),
    )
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
    retained = retained_turn(journal, root, ledger, history, minimum=segment_start)
    if retained:
        conversation = deepcopy(retained.body["input"])
        call_index = history.call_start(retained.index)
    else:
        conversation = deepcopy(original["input"]) if restart_original else context.restart(segment)
    policy = window_policy(contract, root["stage"])
    prior_input_items = None
    for index in count(retained.index if retained else segment_start):
        getattr(guard, "checkpoint", guard)()
        retry_first = bool(root.get("attempt_index", 0) and index == start_turn)
        restoring = retained is not None and index == retained.index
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
            body, checkpoint_requested = context.request(
                body, index, segment_start, policy=policy, prior_input_items=prior_input_items
            )
        prior_input_items = len(body["input"])
        turn_journal = model_turns.TurnJournal(journal, root, index, history=history, ledger=ledger)
        turn, prepared_phase, request_snapshot = turn_journal.stage_prepare(
            body,
            original_record=original_record,
            admission_refs=getattr(guard, "admission_refs", lambda: [])(),
            pending_events=context.pending_events,
        )
        context.pending_events = []
        # A completed response already has its own charged usage. Only an
        # unsubmitted request can consume an exact count for dispatch.
        pending_count = None if restoring else context.receipt(body)
        prior = ledger.before(index)
        physical = type(gateway)(
            turn_journal,
            gateway.provider_factory,
            sleep=gateway.sleep,
            poll_seconds=gateway.poll_seconds,
            total_input_ceiling=gateway.total_input_ceiling,
            cost_limit_microusd=gateway.cost_limit_microusd,
        )
        try:
            response = physical.invoke_once(
                turn,
                profile,
                limits=limits,
                totals=dict(
                    input=totals["input"] + prior["input"], output=totals["output"] + prior["output"]
                ),
                guard=guard,
                full_response=True,
                count_receipt=pending_count,
                prepared_phase=prepared_phase,
                request_snapshot=request_snapshot,
                manifest_snapshot=manifest_snapshot,
                input_limits=input_policy.get(index, input_policy[None]),
            )
        except RunFailure as error:
            account_usage(journal, root, profile, history, ledger=ledger)
            current = model_turns.rows(journal, root)[-1]
            journal.transition(root, current["status"])
            raise RunFailure(error.code, run_id=root["run_id"], invocation_id=root["invocation_id"]) from None
        usage = account_usage(journal, root, profile, history, ledger=ledger)
        failed_searches = (
            web_search.record(journal, root, history, response, index, search_version)
            if search_enabled
            else []
        )
        calls = parse_tool_calls(response, web_search=search_enabled)
        continuation_response = web_search.continuation_response(response, failed_searches)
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
                    index,
                    guard,
                    runtime_texts=context.runtime_texts,
                )
                continue
            text = gateway._output_text(root, response, web_search=search_enabled)
            final = deepcopy(response)
            final["metadata"] = original["metadata"]
            final["usage"] = dict(
                input_tokens=usage["input"], output_tokens=None if usage["unknown"] else usage["known_output"]
            )
            phase = journal.publication(root)
            phase.event(
                "source_tools_final_response",
                reply=WireReply(json.dumps(final, ensure_ascii=False, allow_nan=False).encode()),
                data=dict(
                    provider_response_id=final["id"], turn_index=index, turn_id=str(turn["invocation_id"])
                ),
            )
            phase.transition(
                "response_completed",
                provider_id=final["id"],
                input_tokens=usage["input"],
                output_tokens=None if usage["unknown"] else usage["known_output"],
            )
            phase.commit()
            return text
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
                journal, root, proxy, execution_contract, call, call_index, index, guard, history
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
            conversation = context.restart(segment)
            segment_start = index + 1
