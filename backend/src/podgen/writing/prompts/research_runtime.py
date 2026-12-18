"""Pin the instructional runtime messages of research continuation in each manifest."""

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError

from . import composition
from .snapshot import instruction_snapshot

KEY = "research_runtime_instructions"
VERSION = "research-runtime-instructions/1"
BLOCKS = ("checkpoint", "deferred", "structured")


@instruction_snapshot()
def pin():
    blocks = {name: composition.render("research-continuation.md#" + name) for name in BLOCKS}
    value = dict(contract=VERSION, blocks=blocks, sha256=digest(blocks))
    from_manifest({KEY: value})
    return value


def from_manifest(manifest):
    value = manifest.get(KEY)
    if (
        not isinstance(value, dict)
        or set(value) != {"contract", "blocks", "sha256"}
        or value["contract"] != VERSION
        or not isinstance(value["blocks"], dict)
        or set(value["blocks"]) != set(BLOCKS)
        or any(not isinstance(text, str) or not text.strip() for text in value["blocks"].values())
        or digest(value["blocks"]) != value["sha256"]
    ):
        raise ContractError("invalid_pinned_research_runtime_instructions")
    return value["blocks"]
