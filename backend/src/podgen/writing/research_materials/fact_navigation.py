"""Fact-checkers see the source passages behind each report section they open."""

KEY = "fact_research_navigation"
VERSION = "shown-source-passages/1"


def attach(body):
    from podgen.writing.prompts.composition import read

    return body + read("research-navigation.md")


def enabled(contract, stage):
    return bool(contract) and (stage == "fact-review" or stage.startswith("fact-review-"))
