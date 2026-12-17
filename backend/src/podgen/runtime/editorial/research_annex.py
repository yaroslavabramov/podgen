"""Bind explicit supplemental selections to an exact plan and its accepted review."""

from .research_selection import load


def restore(journal, run_id, materials, manifest=None):
    if not hasattr(materials, "runtime_annex"):
        return
    with journal.read_operation():
        _restore(journal, run_id, materials, manifest)


def _restore(journal, run_id, materials, current_manifest):
    materials.runtime_annex.clear()
    if journal.run(run_id) is None:
        return
    inherited = getattr(getattr(materials, "fixed", None), "source_run_id", None)
    pending, seen = [run_id] + ([inherited] if inherited else []), set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        manifest = (
            current_manifest
            if current == run_id and current_manifest is not None
            else journal.manifest(current)
        )
        for key in ("planning_continuation", "editorial_continuation"):
            if manifest.get(key):
                from uuid import UUID

                pending.append(UUID(manifest[key]["parent_run_id"]))
        for plan_hash, selections in load(journal, current).items():
            materials.runtime_annex.setdefault(plan_hash, []).extend(selections)
