from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.writing.research_materials.views import source_entry


def attach(payload, materials, plan):
    if plan is None:
        return
    selected = getattr(materials, "runtime_annex", {}).get(digest(plan), [])
    admissions = {row.source_id: row for row in getattr(materials, "runtime_admissions", ())}
    reports = []
    for selection in selected:
        row = admissions.get(selection["result_id"])
        if row is None or row.catalog.get("kind") != "research_report":
            raise ContractError("selected_research_annex_missing")
        if row.source_id in {report["result_id"] for report in reports}:
            continue
        report = dict(
            result_id=row.source_id,
            title=row.title,
            selection_reason=selection["reason"],
            text=row.text[:],
            kind="research_synthesis_not_source_evidence",
        )
        if sources := row.catalog.get("reported_source_map"):
            report["reported_source_map"] = (
                [source_entry(item) for item in sources] if isinstance(sources, list) else sources
            )
        reports.append(report)
    if reports:
        payload["supplemental_research"] = reports
