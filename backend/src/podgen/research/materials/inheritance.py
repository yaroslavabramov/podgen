"""Freeze original admission references when a writing run reuses earlier work."""

from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.research.hosted.journal import ResearchJournal

from .admission_reads import entries


def verified_entries(store, materials, inherited, previous):
    accepted = {materials.shared_ref}
    for row in entries(store, inherited=inherited, previous=previous):
        ref = RuntimeRef.model_validate(row["shared_input_ref"])
        if ref not in accepted:
            if not retold(store, row["shared_input_ref"], materials):
                raise ContractError("research_added_source_input_mismatch")
            accepted.add(ref)
        yield row


def freeze(journal, store, materials, guard, parent_run_ids=()):
    """The caller holds the material lock for first enrollment and every subsequent append."""
    frozen = store.get("material-inheritance")
    if frozen is not None:
        return frozen
    parents = list(parent_run_ids)
    fixed_parent = getattr(getattr(materials, "fixed", None), "source_run_id", None)
    if fixed_parent is not None and fixed_parent != store.run_id:
        parents.append(fixed_parent)
    with journal.read_operation():
        if journal.run(store.run_id) is not None:
            manifest = journal.manifest(store.run_id)
            for key in ("planning_continuation", "editorial_continuation"):
                if manifest.get(key):
                    parents.append(UUID(manifest[key]["parent_run_id"]))
    parents = list(dict.fromkeys(parents))
    if store.run_id in parents:
        raise ContractError("research_material_inheritance_cycle")
    rows = {}
    for parent in parents:
        guard()
        source = ResearchJournal(store.repo, store.project, parent)
        for row in entries(source):
            guard()
            if row["shared_input_ref"] != materials.shared_ref.model_dump(mode="json") and not retold(
                store, row["shared_input_ref"], materials
            ):
                raise ContractError("research_inherited_source_input_mismatch")
            source_id = row["source"]["source_id"]
            ref = row["_admission_ref"]
            if source_id in rows and rows[source_id] != ref:
                raise ContractError("research_inherited_source_id_collision")
            rows[source_id] = ref
    frozen = dict(parent_run_ids=[str(parent) for parent in parents], admission_refs=list(rows.values()))
    store.put("material-inheritance", frozen)
    return frozen


def retold(store, shared_input_ref, materials):
    """Sources admitted for the same research remain valid when only who tells the story changed."""
    from podgen.domain.errors import AccessDenied

    from .contracts import same_story_input

    try:
        from .contracts import ResearchPacket

        # Compare the saved inputs themselves, never an in-memory view that may not belong to the reference.
        current = ResearchPacket.model_validate(
            store.repo.get_runtime(store.project, materials.shared_ref)["content"]
        )
        return same_story_input(
            store.repo, store.project, RuntimeRef.model_validate(shared_input_ref), current
        )
    except AccessDenied:
        return False  # an input this actor cannot read is never treated as the same research
