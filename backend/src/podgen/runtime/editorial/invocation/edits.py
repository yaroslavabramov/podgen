"""Use the existing tool journal as the only durable state of a script editing session."""

from podgen.domain.errors import Conflict
from podgen.runtime.editorial.attempts import lineage
from podgen.runtime.editorial.turns import request_payload
from podgen.writing.revision.session import RECEIPTS, SESSION_TOOLS, RevisionSession, offered_tools


def changes(journal, root, *, metadata=None):
    """Batch-load only edits, including the prefix of a technical retry."""
    with journal.read_operation():
        if metadata is None:
            metadata = journal.event_metadata(lineage(journal, root))
        refs = [
            item.reference
            for item in metadata
            if item.kind == "source_tool_result" and item.data["name"] in RECEIPTS
        ]
        records = journal.read_many(refs) if refs else []
    return sorted((record["data"] for record in records), key=lambda item: item["call_index"])


def prepare(journal, root, task, contract, manifest, *, metadata=None):
    if not root["stage"].startswith("revise-"):
        return contract, None
    tools = [t for t in task.get("tools", ()) if t.get("name") in SESSION_TOOLS]
    if not tools:
        return contract, None
    payload = request_payload(dict(task, input=task["input"][:1]))
    operation = payload["revision_operation"]
    if operation["mode"] != "structural" or {t["name"] for t in tools} != offered_tools(operation):
        raise Conflict("script_edit_tools_mismatch")
    rows = [{"speaker": row["speaker"], "text": row["text"]} for row in payload["script"]["utterances"]]
    phase = operation.get("phase")
    session = RevisionSession(
        dict(utterances=rows),
        minimum=manifest["solo_word_budget"]["minimum_words"] if phase else None,
        timing_only=phase == "expand",
        expansion_assignment=manifest["revision_response_schemas"]["structural"]["description"]
        if phase
        else None,
    )
    try:
        session.replay(changes(journal, root, metadata=metadata))
    except ValueError as error:
        raise Conflict("script_edit_history_mismatch") from error
    return dict(contract, definitions=[*contract["definitions"], *tools]), session
