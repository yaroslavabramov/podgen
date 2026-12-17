"""Bind the source corpus, recovery authorization and per-attempt limits to a run."""

from podgen.domain.contracts.common import ArtifactRef
from podgen.domain.errors import ContractError
from podgen.retrieval import RetrievalUnavailable
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.requests import source_tool_contract

from .contracts import RunFailure
from .total_input_recovery import attempt_snapshot, effective_ceiling, effective_cost_limit


def _index(journal, run, shared_ref, retrieval):
    from .streaming_search_index import StreamingSearchIndex

    return StreamingSearchIndex(journal, shared_ref, retrieval, run_id=run.command.run_id, reopen=run.resumed)


def _corpus(journal, run, materials, source, guard):
    contract = (
        source_tool_contract.from_manifest(run.manifest)
        if run.resumed
        else run.manifest.get(source_tool_contract.KEY)
    )
    if contract is None:
        return None
    command = run.command
    try:
        from podgen.writing.source_tools import SourceCorpus

        retrieval = contract.get("retrieval")
        index = _index(journal, run, materials.shared_ref, retrieval) if retrieval is not None else None
        # Bind provenance before the corpus can start lazy document/index preparation.
        if index is not None and guard.supports_publication_snapshot:
            index.access.run_id = command.run_id
        corpus = SourceCorpus(materials, retrieval=retrieval, index=index, defer_indexing=True)
        if contract["version"] == source_tool_contract.CURRENT_RESEARCH_VERSION:
            corpus.material_resolver = source.resolver(command, materials, manifest=run.manifest)
        return corpus
    except (ImportError, RetrievalUnavailable) as error:
        code = "source_search_dependencies_missing" if isinstance(error, ImportError) else str(error)
        journal.status(command.run_id, "needs_attention", code)
        raise RunFailure(code, run_id=command.run_id) from None


def _resume(journal, run, source, guard, recovery, gateway):
    """Recovery and budget checks use one ordered descriptor read under the writing lock."""
    command, manifest = run.command, run.manifest
    recovery.authorize(journal, command, guard=guard)
    if not run.resumed:
        return []
    attempts = attempt_snapshot(journal, command.run_id, manifest=manifest)
    if not recovery.requested:
        from .profiles import load_profile
        from .technical_recovery import resume_current

        try:
            recovered = resume_current(
                journal,
                command,
                gateway=gateway,
                guard=guard,
                attempts=attempts,
                load_profile=lambda ref, stage: load_profile(
                    source.generation, command.project_id, ArtifactRef.model_validate(ref), stage
                ),
            )
        except (RunFailure, ContractError) as error:
            journal.status(command.run_id, "needs_attention", error.code)
            raise
        if recovered is not None:
            # A reconciliation or a new retry may have changed the charged attempts.
            return attempt_snapshot(journal, command.run_id, manifest=manifest)
    return attempts


def bind(journal, run, materials, source, guard, recovery, factory, options):
    command, manifest = run.command, run.manifest
    corpus = _corpus(journal, run, materials, source, guard)
    gateway = ModelGateway(journal, factory, source_corpus=corpus, **options)
    if corpus is not None and guard.supports_publication_snapshot:
        corpus.bind_execution(journal.execution, command.run_id)
    budget_attempts = _resume(journal, run, source, guard, recovery, gateway)
    gateway.total_input_ceiling = effective_ceiling(
        journal, command.run_id, manifest=manifest, attempts=budget_attempts
    )
    gateway.cost_limit_microusd = effective_cost_limit(
        journal, command.run_id, manifest=manifest, attempts=budget_attempts
    )
    return gateway
