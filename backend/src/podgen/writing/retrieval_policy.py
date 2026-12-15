"""Only newly pinned diversity policies expose grouped alias pagination."""

from pydantic import BaseModel, ConfigDict, Field

from podgen.retrieval.config import PASSAGE_POLICY


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Arguments):
    query: str
    within: str | None
    offset: int = Field(ge=0, description="Result position. Start at 0 and use next_offset for more hits.")


class DiverseSearch(Search):
    aliases_of: int | None = Field(
        default=None,
        ge=0,
        description="Null for ranked hits; use next_alias_page arguments to read all original selectors of a grouped passage. Offset then pages aliases, not ranked hits.",
    )


class PersistentSearch(Search):
    result_version: str | None = Field(
        description="Null for a new search; reuse returned result_version with next_offset for exact persistent result pages, including after corpus expansion."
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


GROUPING = (
    "Shared original text is grouped, not independent confirmation. "
    "Overlapping text variants are not equivalent: inspect their exact differences and both original contexts. "
    "Aliases are original window selectors, not claims of exact equivalence. "
    "Use next_alias_page to inspect all original source selectors."
)
