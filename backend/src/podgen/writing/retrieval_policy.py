"""Private retrieval arguments after resolving model-facing search actions."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from podgen.retrieval.config import PASSAGE_POLICY


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Arguments):
    query: str
    within: str | None
    offset: int = Field(ge=0)
    ranking: Literal["hybrid", "bm25"] = "hybrid"


class DiverseSearch(Search):
    aliases_of: int | None = Field(default=None, ge=0)


class PersistentSearch(Search):
    result_version: str | None = None


class DiversePersistentSearch(PersistentSearch, DiverseSearch):
    pass


def search_model(*, policy):
    from podgen.domain.errors import ContractError

    if policy not in (None, PASSAGE_POLICY):
        raise ContractError("unsupported_search_retrieval_policy")
    return DiversePersistentSearch if policy else PersistentSearch
