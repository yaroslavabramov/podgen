"""Native search outcomes belong to their paid Responses turn. They are not source reads."""

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text

KEY = "web_search_receipt_contract"
CURRENT = "responses-web-search-receipt/3"
UNSUCCESSFUL = ("failed", "incomplete")
ACTIONS = ("search", "open_page", "find_in_page")


def _row(item):
    identity, status, action = item.get("id"), item.get("status"), item.get("action")
    if not isinstance(identity, str) or not identity:
        raise ContractError("provider_web_search_incomplete_or_invalid")
    if status not in UNSUCCESSFUL and (
        status != "completed"
        or (action is not None and (not isinstance(action, dict) or action.get("type") not in ACTIONS))
    ):
        raise ContractError("provider_web_search_incomplete_or_invalid")
    return dict(call_id=identity, status=status, action=action)


def outcomes(response):
    rows, error = {}, None
    output = response.get("output")
    if not isinstance(output, list):
        raise ContractError("provider_output_missing")
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "web_search_call":
            continue
        try:
            row = _row(item)
            if row["call_id"] in rows:
                raise ContractError("duplicate_provider_web_search_call")
            rows[row["call_id"]] = row
        except ContractError as exc:
            error = exc
    return list(rows.values()), error


def counts(rows):
    completed = [r for r in rows if r.get("status") not in UNSUCCESSFUL]
    return dict(
        tool_calls=len(completed),
        search_calls=sum(bool(r["action"]) and r["action"]["type"] == "search" for r in completed),
        unknown_action_calls=sum(r["action"] is None for r in completed),
        unsuccessful_tool_calls=len(rows) - len(completed),
    )


def receipt(response_id, turn, rows):
    usage = counts(rows)
    return dict(
        contract=CURRENT,
        turn_index=turn,
        provider_response_id=response_id,
        calls=rows,
        **usage,
        relationship="navigation_not_source_evidence",
        billing="provider_tool_calls_separate_from_token_usage; amount_unknown",
    )


def record(journal, root, history, response, turn):
    rows, error = outcomes(response)
    if rows and turn not in history.web_search_turns:
        phase = journal.publication(root)
        phase.event(
            "source_web_search",
            data=receipt(response["id"], turn, rows),
            history=history,
        )
        phase.commit()
    if error:
        raise error
    return [r for r in rows if r.get("status") in UNSUCCESSFUL]


def continuation_response(response, failed):
    """Only the next model turn receives this view. The native receipt stays intact."""
    if not failed and not any(
        item.get("type") == "web_search_call" and item.get("action") is None for item in response["output"]
    ):
        return response
    # Responses accepts terminal search items as history when the native action
    # is present. Some failures omit it. Never invent one or promote its query
    # or source content into an instruction.
    output = [
        item
        for item in response["output"]
        if item.get("type") != "web_search_call"
        or isinstance(item.get("action"), dict)
        and item["action"].get("type") in ACTIONS
    ]
    if not failed:
        return dict(response, output=output)
    notice = prompt_text("research-tools", "notice")
    # A preceding notice would be dropped with the compacted history.
    start = max((i + 1 for i, item in enumerate(output) if item.get("type") == "compaction"), default=0)
    output.insert(start, dict(role="developer", content=notice))
    return dict(response, output=output)


def has_web_search(body):
    return any(t.get("type") == "web_search" for t in body.get("tools", []))


def context_limit(body, profile):
    # Responses hosted web search has its own 128k window, even for larger models.
    return min(profile.context_limit, 128000) if has_web_search(body) else profile.context_limit
