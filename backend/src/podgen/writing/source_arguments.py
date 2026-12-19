"""Provider-neutral strict JSON functions. Positions count Unicode code points in the frozen source."""

from pydantic import Field

from podgen.domain.errors import ContractError
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.retrieval_policy import Arguments as Arguments
from podgen.writing.retrieval_policy import Search as Search


class Read(Arguments):
    source_id: str
    start: int = Field(
        ge=0,
        description=prompt_text("source-tools", "Read.start"),
    )
    end: int | None = Field(description=prompt_text("source-tools", "Read.end"))


METHODS = {
    "search_sources": (
        Search,
        prompt_text("source-tools", "search_sources.1"),
    ),
    "read_source": (
        Read,
        prompt_text("source-tools", "read_source.1"),
    ),
}


HYBRID_QUERY = prompt_text("source-tools", "search.query")


def function(name, model, description, **fields):
    """Render once from the execution model, with explicit context-specific field descriptions."""
    from podgen.writing.retrieval_policy import DiverseSearch, schema

    parameters = schema(model) if issubclass(model, DiverseSearch) else model.model_json_schema()
    for field, text in fields.items():
        param = parameters["properties"].get(field)
        if param is None or "description" in param:
            raise ContractError("invalid_tool_field_description", f"{name}.{field}")
        param["description"] = text
    return dict(type="function", name=name, description=description, parameters=parameters, strict=True)


def definitions(*, retrieval=False, retrieval_policy=None):
    """Card-based requests. Report sections have a different scope and a separate contract."""
    from podgen.writing.retrieval_policy import GROUPING, search_model

    model = search_model(persistent=False, policy=retrieval_policy)
    description = METHODS["search_sources"][1]
    if retrieval:
        description = prompt_text("source-tools", "description")
    if retrieval_policy:
        description += " " + GROUPING
    return [
        function(
            "search_sources",
            model,
            description,
            query=HYBRID_QUERY if retrieval else prompt_text("source-tools", "query.not-retrieval"),
            within=prompt_text("source-tools", "within"),
        ),
        function("read_source", *METHODS["read_source"], source_id=prompt_text("source-tools", "source_id")),
    ]
