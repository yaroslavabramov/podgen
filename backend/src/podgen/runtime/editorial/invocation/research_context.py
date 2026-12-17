"""Explicit model-authored checkpoints, locally sized context segments."""

import json
from copy import deepcopy

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError, RunFailure
from podgen.runtime.editorial import wire_budget
from podgen.runtime.models import research_window
from podgen.runtime.models.web_search import context_limit


class ResearchContext:
    def __init__(
        self,
        journal,
        root,
        profile,
        original,
        history,
        *,
        history_view=None,
        runtime_texts,
    ):
        self.runtime_texts = runtime_texts
        self.journal, self.root, self.profile = journal, root, profile
        self.original, self.history = original, history
        self.history_view = history_view

    def event(self, kind, data, *, reply=None):
        phase = self.publication()
        ref = phase.event(kind, data=data, reply=reply, history=self.history)
        phase.commit()
        return ref

    def publication(self):
        return self.journal.publication(self.root)

    def request(self, body, index, segment_start, *, policy=None, prior_input_items=None):
        size = wire_budget.estimate_input(body)
        checkpoint = index > segment_start and research_window.needs_checkpoint(
            body, self.profile, size, policy
        )
        result = (
            research_window.checkpoint_request(body, instructions=self.runtime_texts) if checkpoint else body
        )
        if checkpoint:
            size = wire_budget.estimate_input(result)
        required = size + self.profile.output_limit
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
            size = wire_budget.estimate_input(result)
            required = size + self.profile.output_limit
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
        blob = phase.blob(
            json.dumps(conversation, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        )
        view = {}
        if self.history_view is not None:
            from podgen.runtime.models import research_history_view

            if self.history_view != research_history_view.VERSION:
                raise ContractError("unsupported_research_history_view")
            semantic = research_history_view.encoded(research_history_view.conversation(conversation))
            view = dict(
                history_view=self.history_view,
                history_blob=phase.blob(semantic.encode()).model_dump(mode="json"),
            )
        ref = phase.event(
            "source_context_segment",
            data=dict(
                next_turn=turn_index + 1,
                checkpoint_call_index=call_index,
                checkpoint_result_ref=RuntimeRef(
                    record_kind="tool_execution", record_id=saved["_record_id"]
                ).model_dump(mode="json"),
                conversation_blob=blob.model_dump(mode="json"),
                **view,
            ),
            history=self.history,
        )
        phase.commit()
        return self.history.read(ref)

    def restart(self, segment):
        index = segment["data"]["checkpoint_call_index"]
        saved = self.history.for_call("source_tool_result", index)[0]
        args = saved["data"]["arguments"]
        payload = dict(
            runtime_continuation=dict(
                checkpoint=saved["data"]["result"]["checkpoint"],
                resume_state=args["resume_state"],
                receipt_ids=args["receipt_ids"],
                full_working_state=dict(tool="read_work_history", kind="tool_result", index=index),
                archived_conversations=dict(tool="list_work_history", offset=0),
            )
        )
        return deepcopy(self.original["input"]) + [
            dict(
                role="user",
                content=[
                    dict(
                        type="input_text", text=json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                    )
                ],
            )
        ]
