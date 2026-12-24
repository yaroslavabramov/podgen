"""Versions shared by the writing manifest, research orders and run exports."""

RESEARCH_TOOLS = "frozen-corpus-tools/13"

MEANING_SEARCH = "search_by_meaning"
KEYWORD_SEARCH = "search_keywords"
SEARCH_ACTIONS = frozenset({MEANING_SEARCH, KEYWORD_SEARCH, "continue_search"})
