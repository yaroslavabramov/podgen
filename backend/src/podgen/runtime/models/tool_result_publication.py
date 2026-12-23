"""Freshly bind server-produced material references before a tool checkpoint."""

from podgen.domain.references import walk_values
from podgen.domain.source_tools import SEARCH_ACTIONS


def bind_material_result(journal, root, name, result):
    if name in ("request_source", "request_research"):
        journal.execution.prepare(root["run_id"], inputs=[ref for _, _, ref in walk_values(result)])


def prepare_result(
    journal,
    root,
    data,
    result,
    *,
    history=None,
    diagnostics=None,
    record_call=False,
    search_delivery=None,
    reading_links=None,
):
    bind_material_result(journal, root, data["name"], result)
    phase = journal.publication(root)
    ref = stage_result(
        phase,
        data,
        result,
        history=history,
        diagnostics=diagnostics,
        record_call=record_call,
        search_delivery=search_delivery,
        reading_links=reading_links,
    )
    return phase, ref


def stage_result(
    phase, data, result, *, history, record_call, diagnostics=None, search_delivery=None, reading_links=None
):
    phase.turn_index = data["turn_index"]
    phase.kind = "tool_result"
    if data["name"] in SEARCH_ACTIONS and diagnostics is not None:
        phase.event("source_search_diagnostics", data=dict(call_index=data["call_index"], **diagnostics))
    if record_call:
        phase.event("source_tool_call", data=data, history=history)
    record = dict(data, result=result)
    if reading_links:
        record["reading_links"] = reading_links
    if data["name"] in SEARCH_ACTIONS and search_delivery is not None:
        record["search_delivery_identity"] = search_delivery
    return phase.event("source_tool_result", data=record, history=history)
