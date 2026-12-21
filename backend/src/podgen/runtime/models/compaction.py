"""Native compaction for multi-turn writing requests. No separate summary calls."""

from copy import deepcopy

from podgen.domain.errors import ContractError

from .web_search import context_limit, has_web_search

MESSAGES_BETA = "compact-2026-01-12"


def configure(body, profile):
    # Leave room for a batch of search results to arrive before the trigger fires.
    limit = context_limit(body, profile)
    target = min(90_000 if has_web_search(body) else 200_000, limit * 3 // 4)
    if profile.provider == "openai":
        body["context_management"] = [dict(type="compaction", compact_threshold=target)]
    elif profile.provider == "anthropic":
        trigger = dict(type="input_tokens", value=max(50_000, target))
        body["context_management"] = dict(edits=[dict(type="compact_20260112", trigger=trigger)])


def validate(item):
    content = item.get("encrypted_content")
    if not isinstance(content, str) or not content.strip():
        raise ContractError("provider_invalid_compaction")


def active_input(items):
    # The journal retains the original commission for section assembly and
    # restart. It is already covered by the provider's summary on the wire.
    if len(items) > 1 and items[0].get("role") == "user":
        second = items[1]
        if second.get("type") == "compaction" or (
            second.get("type") == "anthropic_assistant"
            and second["content"]
            and second["content"][0]["type"] == "compaction"
        ):
            return items[1:]
    return items


def append(conversation, response, provider):
    """Replay only the latest compacted suffix, preserving native items verbatim."""
    if provider == "anthropic":
        blocks = response["anthropic_content"]
        for index in reversed(range(len(blocks))):
            if blocks[index]["type"] == "compaction":
                del conversation[1:]
                blocks = blocks[index:]
                break
        conversation.append(dict(type="anthropic_assistant", content=deepcopy(blocks)))
        return

    output = response["output"]
    for index in reversed(range(len(output))):
        if output[index].get("type") == "compaction":
            del conversation[1:]
            output = output[index:]
            break
    conversation.extend(deepcopy(output))
