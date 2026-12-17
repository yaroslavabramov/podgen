"""Pin inherited resources and explicit added allowances without upgrading the source run."""

from copy import deepcopy
from uuid import UUID

from podgen.domain import cost_budget
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.repository import timestamp
from podgen.writing.revision import terminal_cut

from ..contracts import WritingRunCommand, command_payload
from . import STAGES

KEY = "editorial_continuation"


VERSION = "editorial-continuation/1"


def offset(manifest):
    binding = manifest.get(KEY)
    if binding is None:
        return 0
    if binding.get("contract") not in (VERSION, terminal_cut.VERSION):
        raise ContractError("unknown_editorial_continuation_contract")
    return binding["revisions_completed_before"]


def previous_reader_source(journal, run_id):
    """Explicit parent lookup for the first local reread; no implicit cross-run journal fallback."""
    manifest = journal.manifest(run_id)
    binding = manifest.get(KEY)
    if binding is None:
        return None
    parent = UUID(binding["parent_run_id"])
    source_command = WritingRunCommand.model_validate(journal.manifest(parent)["command"])
    return parent, f"reader-review-{source_command.max_script_revisions}", binding["reading_refs"]["reader"]


def assemble(command, parent, binding):
    source = WritingRunCommand.model_validate(parent["command"])
    last = source.max_script_revisions
    mapping = {
        "revise-1": f"revise-{last}",
        "reader-review-1": f"reader-review-{last}",
        "fact-review-1": f"fact-review-{last}",
    }
    manifest = deepcopy(parent)
    manifest.update(
        command=command_payload(command), stages=list(STAGES), created_at=timestamp(), **{KEY: binding}
    )
    manifest.pop("planning_continuation", None)
    manifest.pop("initial_script_hash", None)
    for field in ("prompt_refs", "role_instructions_versions", "response_schemas"):
        manifest[field] = {stage: deepcopy(parent[field][original]) for stage, original in mapping.items()}
    if command.editorial_terminal_cut:
        manifest[terminal_cut.SCHEMA_KEY] = terminal_cut.response_schema()
        if binding["terminal_cut_cost_budget"] is not None:
            manifest[cost_budget.KEY] = deepcopy(binding["terminal_cut_cost_budget"])
    if "writer_response_contract" in parent:
        from podgen.writing.author_reply import contract_pin, verify_pin

        labels = parent["writer_response_contract"]["speakers"]
        verify_pin(parent, labels)
        manifest["writer_response_contract"] = contract_pin(manifest, labels)
    return manifest


def verify_assembly(command, parent, binding, actual):
    expected = assemble(command, parent, binding)
    if {k: v for k, v in actual.items() if k != "created_at"} != {
        k: v for k, v in expected.items() if k != "created_at"
    }:
        raise ContractError("editorial_continuation_resources_changed")


def load_seed(journal, manifest, read_outcome):
    binding = manifest[KEY]
    parent = UUID(binding["parent_run_id"])
    parent_manifest = journal.manifest(parent)
    outcome = read_outcome(journal, parent)
    if (
        digest(parent_manifest) != binding["parent_manifest_hash"]
        or outcome is None
        or digest(outcome) != binding["outcome_hash"]
        or outcome["script_ref"] != binding["script_ref"]
        or outcome["script_hash"] != binding["script_hash"]
        or outcome["reading_refs"] != binding["reading_refs"]
    ):
        raise ContractError("editorial_continuation_seed_changed")

    verify_assembly(WritingRunCommand.model_validate(manifest["command"]), parent_manifest, binding, manifest)
    script = journal.read(RuntimeRef.model_validate(binding["script_ref"]))["output"]
    readings = {
        kind: journal.read(RuntimeRef.model_validate(ref))["output"]
        for kind, ref in binding["reading_refs"].items()
    }
    return script, binding["script_ref"], readings, binding["reading_refs"]
