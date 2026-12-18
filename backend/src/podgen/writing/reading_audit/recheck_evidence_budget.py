"""Bound on retained evidence text sent to a factual recheck."""

# Full text of readable previous evidence is sent within this many characters, most
# contested decisions first; the rest, and every repeat of one passage, goes as an exact
# read_source range.
BUDGET_CHARS = 60_000
