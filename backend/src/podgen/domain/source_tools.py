"""Versions shared by the writing manifest, research orders and run exports."""

RESEARCH_TOOLS = "frozen-corpus-tools/12"

SEARCH_RANKINGS = {"search_sources": "hybrid", "search_keywords": "bm25"}
SEARCH_ACTIONS = frozenset({*SEARCH_RANKINGS, "continue_search"})
