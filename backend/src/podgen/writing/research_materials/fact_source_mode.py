"""An explicit fact-review input variant, never a production default or a new evidence meaning."""

import json
from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.domain.source_tools import SEARCH_ACTIONS
from podgen.writing.prompts.text import text as prompt_text

KEY = "fact_review_input_mode"
VERSION = "retained-sources-only/1"
ALLOWED_TOOLS = frozenset(
    {
        *SEARCH_ACTIONS,
        "read_source",
        "list_sources",
        "request_source",
        "save_working_state",
        "list_work_history",
        "read_work_history",
    }
)
HIDDEN_FIELDS = {"research_contents", "research_results", "supplemental_research"}


def validate(mode):
    if mode not in (None, VERSION):
        raise ContractError("unsupported_fact_review_input_mode")
    return mode


def schema(value):
    result = deepcopy(value)
    fields = result.get("$defs", {}).get("SourcedFactFinding", {}).get("properties", {})
    if "support_labels" not in fields:
        raise ContractError("fact_source_only_schema_baseline_mismatch")
    labels = fields["support_labels"]
    labels["description"] = prompt_text("research-tools", "support_labels.sources_only")
    labels["items"].pop("enum", None)
    if fields["source_read_ids"].get("description") != prompt_text("research-tools", "source_read_ids"):
        raise ContractError("fact_source_only_schema_baseline_mismatch")
    fields["source_read_ids"]["description"] = prompt_text("research-tools", "source_read_ids.sources_only")
    return result


def request(body, mode, *, source_instruction_variant=None):
    if validate(mode) is None:
        return body
    if body["metadata"]["podgen_stage"] != "fact-review":
        raise ContractError("fact_source_only_requires_initial_fact_review")
    from .source_instruction_variant import resolve

    result = deepcopy(body)
    result["instructions"] = resolve(source_instruction_variant, result["instructions"])
    if {t["name"] for t in result["tools"] if t["type"] == "function"} != ALLOWED_TOOLS:
        raise ContractError("fact_source_only_tool_baseline_mismatch")
    result["text"]["format"]["schema"] = schema(result["text"]["format"]["schema"])
    for message in result["input"]:
        if message.get("role") != "user":
            continue
        for part in message["content"]:
            if part.get("type") != "input_text":
                raise ContractError("fact_source_only_payload_baseline_mismatch")
            payload = json.loads(part["text"])
            for field in HIDDEN_FIELDS:
                payload.pop(field, None)
            part["text"] = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return result


def initialize(corpus, materials, source_type):
    loaded = {doc.path: doc for doc in materials.documents}
    corpus.research_materials = materials
    corpus.research_sources = {row.source_id: row for row in materials.packet.sources}
    corpus.research_sections = {}
    corpus.research_texts = {}
    specs = {doc.key: doc for doc in materials.packet.documents if doc.purpose == "primary"}
    for source in materials.packet.sources:
        if source.document in specs and source.status in ("available", "partial"):
            spec = specs[source.document]
            corpus.documents[source.source_id] = source_type(
                source.title, loaded[spec.source_path].text, spec.sha256
            )


def for_request(manifest, stage):
    from .source_instruction_variant import from_manifest

    if not (manifest.get("source_tool_contract") or {}).get(KEY):
        return None
    return from_manifest(manifest, stage)
