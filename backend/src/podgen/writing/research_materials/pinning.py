"""Freeze the research admission, projection and reading adapter independently of releases."""

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.domain.source_tools import RESEARCH_TOOLS
from podgen.research.materials.contracts import VERSION
from podgen.research.materials.sections import SECTIONING

SCHEMA = "research-evidence-descriptions/1"
INSTRUCTIONS = "research-material-reading/1"

KEY = "research_material_contract"
PROJECTION = "research-section-views/2"


def pin(materials):
    return dict(
        version=VERSION,
        sectioning=SECTIONING,
        projection=PROJECTION,
        instructions=INSTRUCTIONS,
        schema=SCHEMA,
        input_ref=materials.shared_ref.model_dump(mode="json"),
        packet_hash=digest(materials.packet.model_dump(mode="json")),
    )


def validate(materials, manifest):
    if manifest.get(KEY) != pin(materials):
        raise ContractError("research_material_contract_binding_mismatch")
    tools = manifest.get("source_tool_contract")
    if not isinstance(tools, dict) or tools.get("version") != RESEARCH_TOOLS:
        raise ContractError("research_source_tool_contract_missing")


def role_instructions(materials, role, *, format=None):
    from podgen.writing import behavior

    return behavior.instructions(role, format or materials.format)
