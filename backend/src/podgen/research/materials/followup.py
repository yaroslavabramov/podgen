"""Own the transition from one accepted question to one immutable provider job."""

from uuid import UUID, uuid5

from podgen.domain.errors import Conflict, ContractError
from podgen.research.hosted.commission import checked_request
from podgen.research.hosted.contracts import ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import prepare
from podgen.research.instructions import text as research_text


def configuration(run_id, materials, arguments, line, parent):
    episode_assignment = materials.packet.assignment.model_dump(mode="json")
    episode_assignment.pop("duration_estimate", None)
    targeted = arguments.get("research_contract") == "targeted-script-context/1"
    if targeted and not line:
        raise ContractError("bound_research_requires_line_researcher")
    return ResearchConfig(
        run_id=run_id,
        instructions=line.instructions if line else parent["instructions"],
        profile=line.profile if line else parent["profile"],
        assignment=dict(
            user_request=arguments["question"],
            output_language=materials.output_language,
            scope=dict(source_mode="open_web"),
            reason=arguments["reason"],
            **(
                dict(
                    script_context={
                        k: v
                        for k, v in (arguments.get("script_context") or {}).items()
                        if k in {"anchors", "utterances"}
                    }
                )
                if targeted
                else dict(episode_assignment=episode_assignment)
            ),
            task=research_text("materials", "followup.task"),
        ),
    )


def _binding(original, child, arguments, manifest):
    targeted = arguments.get("research_contract") == "targeted-script-context/1"
    return dict(
        contract="targeted-research-handoff/2" if targeted else "targeted-research-handoff/1",
        **(dict(script_binding=arguments.get("script_context")) if targeted else {}),
        child_run_id=str(child.run_id),
        question=arguments["question"],
        reason=arguments["reason"],
        request_hash=manifest["request_hash"],
        parent_report_ref=original.ref("result").model_dump(mode="json"),
        request_ref=child.ref("manifest").model_dump(mode="json"),
    )


def open_job(resolver, store, key, arguments, operation_id, line):
    """Publish the child and its parent binding together under both run locks."""
    original = ResearchJournal(store.repo, store.project, UUID(resolver.preparation["research_run_id"]))
    child = ResearchJournal(store.repo, store.project, uuid5(operation_id, "targeted-research"))
    request = store.ref(key + ":handoff")
    manifest, result = child.ref("manifest"), child.ref("result")
    inputs = store
    with inputs.read_operation():
        persisted = inputs.repo.get_existing_runtimes(store.project, (request, manifest, result))
        saved = persisted.get(request)
        if saved is not None:
            value = checked_request(persisted.get(manifest))
            if value["config"]["run_id"] != str(child.run_id) or saved != _binding(
                original, child, arguments, value
            ):
                raise Conflict("research_handoff_binding_changed")
            return child, saved, persisted.get(result)
        parent = None if line else original.get("manifest")["config"]
    config = configuration(child.run_id, resolver.materials, arguments, line, parent)

    def handoff(value):
        return request, _binding(original, child, arguments, value)

    prepared = prepare(child, config, handoff=handoff)
    # A pre-existing child can finish while its parent is being attached.
    # A new commission cannot have a report yet.
    report = child.get("result") if manifest in persisted else None
    return child, _binding(original, child, arguments, prepared), report
