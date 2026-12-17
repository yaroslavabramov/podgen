from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError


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
        reports.append(
            dict(
                result_id=row.source_id,
                title=row.title,
                selection_reason=selection["reason"],
                text=row.text[:],
                reported_source_map=row.catalog.get("reported_source_map", {}),
                kind="research_synthesis_not_source_evidence",
            )
        )
    if reports:
        payload["supplemental_research"] = reports
