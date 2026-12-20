"""Use the existing tool journal as the only durable state of a script editing session."""

import json

from podgen.domain.errors import Conflict
from podgen.runtime.editorial.attempts import lineage
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.editorial.workflow import unwrap_author_result
from podgen.runtime.requests import expansion
from podgen.runtime.requests.cache_layout import content
from podgen.writing.author_reply import MaterialRequest
from podgen.writing.revision.contracts import StructuralRevision
from podgen.writing.revision.session import FINISH, RECEIPTS, SESSION_TOOLS, RevisionSession, offered_tools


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


def expansion_input(task, session):
    """Rebuild from the journaled edits, retaining stable (possibly sparse) paragraph IDs."""
    source = request_payload(dict(task, input=task["input"][:1]))
    operation = dict(mode="structural", phase="expand", **session.continuation())
    payload = expansion.brief(source, script=session.document.read(), operation=operation)
    layout = task["metadata"]["podgen_prompt_cache_layout"]
    return [dict(role="user", content=content(payload, task["metadata"]["podgen_stage"], version=layout))]


def expansion_request(body, manifest):
    body["instructions"] = manifest[expansion.KEY]
    body["tools"] = [tool for tool in body["tools"] if tool.get("name") != FINISH]


def returned_for_length(conversation):
    """Use the durable user turn to bound reminders even when a model call resumes."""
    for item in conversation[1:]:
        if item.get("role") != "user":
            continue
        for part in item["content"]:
            if part.get("type") != "input_text":
                continue
            try:
                payload = json.loads(part["text"])
            except ValueError:
                continue
            if isinstance(payload, dict) and "unfinished_revision" in payload:
                return True
    return False


def followup(session, stage, text, conversation):
    """Return a premature hand-in once. A second short version follows the usual pre-audio decision."""
    if session is None or not (task := session.continuation()) or not task["words_missing"]:
        return None
    if returned_for_length(conversation):
        return None
    try:
        result = unwrap_author_result(text, stage)
        if isinstance(result, MaterialRequest):
            return None
        version = StructuralRevision.model_validate_json(result).version
    except ValueError:
        # Keep ordinary validation and source requests on their original paths.
        return None
    if version != session.version:
        return None
    message = json.dumps(dict(unfinished_revision=task), ensure_ascii=False, separators=(",", ":"))
    return dict(role="user", content=[dict(type="input_text", text=message)])
