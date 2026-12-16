"""Own the transition from one accepted question to one immutable provider job."""

from uuid import UUID, uuid5

from podgen.domain.errors import Conflict
from podgen.research.hosted.commission import checked_request
from podgen.research.hosted.contracts import ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import prepare


def configuration(run_id, materials, arguments, line, parent):
    episode_assignment = materials.packet.assignment.model_dump(mode="json")
    episode_assignment.pop("duration_estimate", None)
    targeted = arguments.get("research_contract") == "targeted-script-context/1"

    from .targeted import INSTRUCTIONS

    return ResearchConfig(
        run_id=run_id,
        instructions=line.instructions if line else INSTRUCTIONS if targeted else parent["instructions"],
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
            task="Resolve this specific open question; do not repeat the general episode research.",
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
    """Resume the exact saved commission without preparing it again.

    The caller owns the material journal lock. A crash before the handoff
    leaves at most a prepared job, which prepare() reconciles by fixed ID.
    """
    original = ResearchJournal(store.repo, store.project, UUID(resolver.preparation["research_run_id"]))
    child = ResearchJournal(store.repo, store.project, uuid5(operation_id, "targeted-research"))
    request = store.ref(key + ":handoff")
    manifest, result = child.ref("manifest"), child.ref("result")
    inputs = store.for_generation()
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
        parent = None if line else original.for_generation().get("manifest")["config"]
    config = configuration(child.run_id, resolver.materials, arguments, line, parent)
    prepared = prepare(child, config)
    handoff = _binding(original, child, arguments, prepared)
    store.put(key + ":handoff", handoff)
    return child, handoff, child.for_generation().get("result")
