"""Provider functions accept reading references. Only the local reader uses text positions."""

from pydantic import Field

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.retrieval_policy import Arguments as Arguments
from podgen.writing.retrieval_policy import Search as Search


class Read(Arguments):
    ref: str = Field(description=prompt_text("source-tools", "Read.ref"))


class SourceRange(Arguments):
    source_id: str
    start: int = Field(ge=0)
    end: int | None


class SourceQuery(Arguments):
    query: str
    within: str | None


class SearchPage(Arguments):
    ref: str = Field(description=prompt_text("source-tools", "SearchPage.ref"))


def function(name, model, description, **fields):
    """Render once from the execution model, with explicit context-specific field descriptions."""
    parameters = model.model_json_schema()
    for field, text in fields.items():
        param = parameters["properties"].get(field)
        if param is None or "description" in param:
            raise ContractError("invalid_tool_field_description", f"{name}.{field}")
        param["description"] = text
    return dict(type="function", name=name, description=description, parameters=parameters, strict=True)


def search_tool(*, retrieval, policy, within, extra=""):
    instructions = [prompt_text("source-tools", "search" if retrieval else "search.literal")]
    if policy:
        instructions.append(prompt_text("source-tools", "search.grouping"))
    if extra:
        instructions.append(extra)
    return function(
        "search_sources",
        SourceQuery,
        " ".join(instructions),
        query=prompt_text("source-tools", "search.query" if retrieval else "query.not-retrieval"),
        within=within,
    )


def reading_tools():
    yield function("continue_search", SearchPage, prompt_text("source-tools", "continue_search"))
    yield function("read_source", Read, prompt_text("source-tools", "read_source"))


def definitions(*, retrieval=False, retrieval_policy=None):
    """Card-based requests. Report sections have a different scope."""
    return [
        search_tool(
            retrieval=retrieval, policy=retrieval_policy, within=prompt_text("source-tools", "within")
        ),
        *reading_tools(),
    ]
