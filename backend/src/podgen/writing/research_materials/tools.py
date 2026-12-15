"""A separate report reader; its R receipts never enter original-source evidence."""

from pydantic import Field, ValidationError

from podgen.domain.errors import ContractError
from podgen.writing.source_tools.contracts import Arguments

from .views import texts


class ReadMaterial(Arguments):
    material_id: str = Field(description="M identifier from research_contents.")
    start: int = Field(ge=0, description="Section-local Unicode character offset; start at 0 or next_start.")
    end: int | None = Field(description="Exclusive section-local offset, or null to read the next page.")
    context: bool = Field(
        description="Also read separately labelled report context around the returned page. Context has its own report ranges; it does not change the material_passage range or select adjacent materials for the writer."
    )


def initialize(corpus, materials, source_type):
    loaded = texts(materials)
    corpus.research_materials = materials
    corpus.research_texts = loaded
    corpus.research_sections = {f"M{i}": row for i, row in enumerate(materials.packet.sections, 1)}
    corpus.research_sources = {row.source_id: row for row in materials.packet.sources}
    for source in materials.packet.sources:
        if source.document and source.status in ("available", "partial"):
            spec = next(doc for doc in materials.packet.documents if doc.key == source.document)
            corpus.documents[source.source_id] = source_type(
                source.title, loaded[source.document], spec.sha256
            )
    for alias, section in corpus.research_sections.items():
        corpus.cards[alias] = [
            (source, 0, len(corpus.documents[source].text))
            for source in dict.fromkeys(item.source_id for item in section.occurrences)
            if source in corpus.documents
        ]


def read(corpus, arguments, *, read_id, max_read_chars, default_read_chars=2400):
    try:
        args = ReadMaterial.model_validate(arguments)
    except ValidationError as error:
        return dict(
            error="invalid_material_tool_arguments",
            details=error.errors(include_input=False, include_url=False),
        )
    section = corpus.research_sections.get(args.material_id)
    if section is None:
        return dict(error="unknown_material_id")
    if type(max_read_chars) is not int or not 2400 <= max_read_chars <= 9600:
        raise ContractError("invalid_source_tool_read_budget")
    if type(default_read_chars) is not int or not 2400 <= default_read_chars <= max_read_chars:
        raise ContractError("invalid_source_tool_default_read_budget")
    report = corpus.research_texts[section.document]
    length = section.end - section.start
    stop = length if args.end is None else args.end
    if not 0 <= args.start < stop <= length:
        return dict(error="invalid_material_range", material_length=length)
    context_budget = 600 if args.context else 0
    page = (
        min(default_read_chars, max_read_chars - 2 * context_budget)
        if args.end is None
        else max_read_chars - 2 * context_budget
    )
    end = min(stop, args.start + page)
    first, last = section.start + args.start, section.start + end
    context = []
    if args.context:
        for side, a, b in (
            ("before", max(0, first - context_budget), first),
            ("after", last, min(len(report), last + context_budget)),
        ):
            if a < b:
                context.append(dict(position=side, report_start=a, report_end=b, text=report[a:b]))
    keys = list(corpus.research_sections)
    index = keys.index(args.material_id)
    related = list(dict.fromkeys(item.source_id for item in section.occurrences))
    return dict(
        material_passage=dict(
            read_id="R" + read_id.removeprefix("E"),
            material_id=args.material_id,
            title=section.title,
            kind=section.kind,
            start=args.start,
            end=end,
            report_start=first,
            report_end=last,
            text=report[first:last],
        ),
        context=context,
        material_length=length,
        next_start=end if end < stop else None,
        previous_material=keys[index - 1] if index else None,
        next_material=keys[index + 1] if index + 1 < len(keys) else None,
        reported_sources=[
            dict(
                source_id=key,
                citation_number=corpus.research_sources[key].report_number,
                status=corpus.research_sources[key].status,
            )
            for key in related
        ],
        relationship="reported_citations_only_not_verified_source_support",
    )
