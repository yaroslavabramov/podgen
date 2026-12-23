"""Use the existing tool journal as the only durable state of a script editing session."""

from jsonschema import Draft202012Validator, ValidationError

from podgen.domain.errors import Conflict
from podgen.runtime.editorial.attempts import lineage
from podgen.runtime.editorial.invocation.tools import call_data, checked_result
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.models.tool_result_publication import stage_result
from podgen.writing.revision.contracts import response_mode
from podgen.writing.revision.document import CHANGES, TOOLS, ScriptDocument


def changes(journal, root, *, metadata=None):
    """Batch-load only edits, including the prefix of a technical retry."""
    with journal.read_operation():
        if metadata is None:
            metadata = journal.event_metadata(lineage(journal, root))
        refs = [
            item.reference
            for item in metadata
            if item.kind == "source_tool_result" and item.data["name"] in CHANGES
        ]
        records = journal.read_many(refs) if refs else []
    return sorted((record["data"] for record in records), key=lambda item: item["call_index"])


def prepare(journal, root, task, contract, *, metadata=None):
    if not root["stage"].startswith("revise-"):
        return contract, None
    tools = [t for t in task.get("tools", ()) if t.get("name") in TOOLS]
    if not tools:
        return contract, None
    payload = request_payload(dict(task, input=task["input"][:1]))
    operation = payload["revision_operation"]
    if response_mode(operation) != "structural" or {t["name"] for t in tools} != TOOLS:
        raise Conflict("script_edit_tools_mismatch")
    rows = [{"speaker": row["speaker"], "text": row["text"]} for row in payload["script"]["utterances"]]
    session = ScriptDocument(dict(utterances=rows))
    try:
        session.replay(changes(journal, root, metadata=metadata))
    except ValueError as error:
        raise Conflict("script_edit_history_mismatch") from error
    return dict(contract, definitions=[*contract["definitions"], *tools]), session


def execute_batch(history, editor, contract, calls, step, guard):
    """One atomic checkpoint per contiguous group of local script operations."""
    saved = {
        index: history.calls["source_tool_result", index]
        for index, _ in calls
        if ("source_tool_result", index) in history.calls
    }
    if saved:
        # A retained provider answer can contain both committed and unstarted groups.
        records = history.journal.read_many(saved.values())
        saved = {i: row["data"] for i, row in zip(saved, records, strict=True)}
    schemas = {tool["name"]: tool["parameters"] for tool in contract["definitions"] if tool["name"] in TOOLS}
    phase = None
    results = []
    for index, call in calls:
        if index in saved:
            results.append(checked_result(saved[index], call))
            continue
        if phase is None:
            phase = history.journal.publication(history.root)
        data = call_data(call, index, step)
        name, arguments = data["name"], data["arguments"]
        try:
            Draft202012Validator(schemas[name]).validate(arguments)
        except ValidationError:
            result = dict(error="invalid_script_edit_arguments")
        else:
            result = editor.execute(name, arguments, call_index=index)
        stage_result(phase, data, result, history=history, record_call=True)
        results.append(result)
    if phase is not None:
        # The archive checks project membership and the run's inputs at commit.
        phase.commit(guard=guard)
    return results
