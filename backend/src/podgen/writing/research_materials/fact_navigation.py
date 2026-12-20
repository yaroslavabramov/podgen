"""Opt-in factual navigation; historical commissions keep their exact context."""

KEY = "fact_research_navigation"
VERSION = "shown-source-passages/1"


def attach(body):
    from podgen.writing.prompts.composition import read

    return body + read("research-navigation.md")


def enabled(contract, stage):
    return bool(
        contract
        and contract.get(KEY) == VERSION
        and (stage == "fact-review" or stage.startswith("fact-review-"))
    )
