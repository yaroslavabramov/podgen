"""Research-only evidence descriptions; public fields and validation remain unchanged."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.research.materials.contracts import is_research
from podgen.writing.prompts.text import text as prompt_text

VERSION = "research-evidence-descriptions/1"
DESCRIPTIONS = {
    "support_labels": prompt_text("research-tools", "support_labels"),
    "source_read_ids": prompt_text("research-tools", "source_read_ids"),
}


def adapt(materials, stage, schema):
    if not is_research(getattr(materials, "packet", None)) or not (
        stage == "fact-review" or stage.startswith("fact-review-")
    ):
        return schema
    result = deepcopy(schema)
    properties = result.get("$defs", {}).get("SourcedFactFinding", {}).get("properties", {})
    if not set(DESCRIPTIONS) <= set(properties):
        raise ContractError("research_fact_schema_baseline_mismatch")
    for field, description in DESCRIPTIONS.items():
        properties[field]["description"] = description
    return result
