"""Navigation and complete selected sections; no report-to-fact rewriting."""

from enum import Enum, auto
from urllib.parse import urlsplit

from podgen.domain.errors import ContractError
from podgen.research.materials.contracts import texts as texts


def contents(packet):
    rows = packet.sections
    sections = []
    for index, row in enumerate(rows):
        section = dict(
            material_id=row.material_id,
            title=row.title,
            kind=row.kind,
            length=row.end - row.start,
        )
        if index:
            section["previous_material"] = rows[index - 1].material_id
        if index + 1 < len(rows):
            section["next_material"] = rows[index + 1].material_id
        if row.occurrences:
            section["reported_source_ids"] = list(dict.fromkeys(item.source_id for item in row.occurrences))
        sections.append(section)
    return sections


def _is_citation_redirect(url):
    try:
        return urlsplit(url).hostname == "vertexaisearch.cloud.google.com"
    except ValueError:
        return False


def source_entry(source):
    """Keep the usable URL and any distinct citation. Do not change the archived record."""
    row = {key: value for key, value in source.items() if value is not None and value != []}
    reported = row.get("reported_url")
    resolved = row.get("resolved_url")
    if resolved and reported and (reported == resolved or _is_citation_redirect(reported)):
        del row["reported_url"]
    return row


def source_catalog(materials, *, offset=0, limit=None, include_reported_url=False):
    loaded = {doc.path: doc for doc in materials.documents}
    specs = {spec.key: spec for spec in materials.packet.documents}
    result = []
    for source in materials.packet.sources[offset : None if limit is None else offset + limit]:
        resolved = source.resolved_url
        if resolved and _is_citation_redirect(resolved):
            resolved = None
        result.append(
            dict(
                source_id=source.source_id,
                reported_citation_number=source.report_number,
                title=source.title,
                title_origin=source.title_origin,
                reported_domain=source.reported_label,
                status=source.status,
                retained_version=source.acquisition_role,
                length=len(loaded[specs[source.document].source_path].text) if source.document else None,
                resolved_url=resolved,
                coverage=source.coverage,
                limitations=list(source.limitations),
            )
        )
    if include_reported_url:
        for row, source in zip(
            result, materials.packet.sources[offset : None if limit is None else offset + limit], strict=True
        ):
            row["reported_url"] = source.reported_url
    return result


class CatalogView(Enum):
    PAGE = auto()
    NO_TOOLS = auto()

    def entry(self, **metadata):
        if self is CatalogView.NO_TOOLS:
            raise ContractError("catalog_requires_navigation_tools")
        return {"tool": "list_sources", "offset": 0, "version": None, **metadata}


def planning_view(materials, *, navigation=None):
    from podgen.writing.packet_views import assignment_view, validate_model_content

    view = dict(research_contents=contents(materials.packet))
    if navigation is None:
        view["source_catalog"] = [source_entry(row) for row in source_catalog(materials)]
    elif navigation is not CatalogView.NO_TOOLS:
        view["source_catalog"] = navigation.entry(
            offset=0, initial_source_count=len(materials.packet.sources)
        )
    validate_model_content(dict(assignment=assignment_view(materials.packet), **view))
    return view


def selected_sections(materials, selected):
    """The accompanying research_contents already identifies each section and its sources."""
    loaded = texts(materials)
    allowed = {row.material_id for row in materials.packet.sections}
    if set(selected) - allowed:
        raise ContractError("research_unknown_selected_material")
    return [
        dict(card_id=row.material_id, text=loaded[row.document][row.start : row.end])
        for row in materials.packet.sections
        if row.material_id in selected
    ]


def fact_bibliography(materials):
    return [
        dict(
            source=row["title"],
            source_id=row["source_id"],
            status=row["status"],
            retained_version=row["retained_version"],
            title_origin=row["title_origin"],
            length=row["length"],
            reported_citation_number=row["reported_citation_number"],
            resolved_url=row["resolved_url"],
            coverage=row["coverage"],
            limitations=row["limitations"],
            bibliography_status="source_catalog_metadata_not_claim_evidence",
        )
        for row in source_catalog(materials)
    ]
