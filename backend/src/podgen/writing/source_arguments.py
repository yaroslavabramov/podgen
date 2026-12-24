"""Provider functions accept reading references. Only the local reader uses text positions."""

from pydantic import Field

from podgen.domain.errors import ContractError
from podgen.domain.source_tools import KEYWORD_SEARCH, MEANING_SEARCH
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.retrieval_policy import Arguments as Arguments


class Read(Arguments):
    ref: str = Field(description=prompt_text("source-tools", "Read.ref"))


class SourceRange(Arguments):
    source_id: str
    start: int = Field(ge=0)
    end: int | None


class MeaningSearch(Arguments):
    question: str = Field(description=prompt_text("source-tools", "MeaningSearch.question"))
    within: str | None


class KeywordSearch(Arguments):
    terms: str = Field(description=prompt_text("source-tools", "KeywordSearch.terms"))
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


def search_tools(*, within):
    yield function(MEANING_SEARCH, MeaningSearch, prompt_text("source-tools", MEANING_SEARCH), within=within)
    yield function(KEYWORD_SEARCH, KeywordSearch, prompt_text("source-tools", KEYWORD_SEARCH), within=within)


def reading_tools():
    yield function("continue_search", SearchPage, prompt_text("source-tools", "continue_search"))
    yield function("read_source", Read, prompt_text("source-tools", "read_source"))
