"""Only newly pinned diversity policies expose grouped alias pagination."""

from pydantic import BaseModel, ConfigDict, Field

from podgen.retrieval.config import PASSAGE_POLICY
from podgen.writing.prompts.text import text as prompt_text


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Arguments):
    query: str
    within: str | None
    offset: int = Field(ge=0, description=prompt_text("source-tools", "Search.offset"))


class DiverseSearch(Search):
    aliases_of: int | None = Field(
        default=None,
        ge=0,
        description=prompt_text("source-tools", "DiverseSearch.aliases_of"),
    )


class PersistentSearch(Search):
    result_version: str | None = Field(
        description=prompt_text("source-tools", "PersistentSearch.result_version")
    )


class DiversePersistentSearch(PersistentSearch, DiverseSearch):
    pass


def search_model(*, persistent, policy):
    from podgen.domain.errors import ContractError

    if policy not in (None, PASSAGE_POLICY):
        raise ContractError("unsupported_search_retrieval_policy")
    if persistent:
        return DiversePersistentSearch if policy else PersistentSearch
    return DiverseSearch if policy else Search


def schema(model):
    value = model.model_json_schema()
    value["required"] = list(value["properties"])
    value["properties"]["aliases_of"].pop("default", None)
    return value


GROUPING = prompt_text("source-tools", "search.grouping")
