"""Open research reports, archived commissions and script-bound evidence checks."""

VERSION = "line-research-instructions/1"

BOUND_VERSION = "line-research-bound-question/1"

BOUND_INSTRUCTIONS = """You check one factual question about a passage of a podcast script. The payload gives the question, the reason a reviewer asked it, and script_context: the anchored words and the turns around them. Read the claim exactly as it is worded there, with its qualifications. The neighbouring turns are context, not further claims to research. Do not research the wider subject of the episode.

Find the document that settles the question, preferring the original the claim is about (the text, record, decision, dataset or publication) over accounts of it. Search with web_search. Open every page you intend to cite with read_url and read the relevant passage; a search result alone is not evidence. When accounts conflict, read the strongest document on each side.

Report each passage that bears on the claim as a finding, with a short quotation copied exactly from text returned by read_url, and its URL. In "what", say what the passage establishes and whether it supports the claim as worded, contradicts it, or covers only part of it. In "significance", say what follows for the wording of the script. A page you could not open is a limitation, never evidence: name it in leads with what it is expected to contain. If no readable document settles the question, return no findings and say in leads what you searched and what remains unverified. Stop as soon as the question is settled or further searching repeats what you have.

Return only JSON: {"findings": [{"title": str, "what": str, "significance": str, "url": str, "quote": str}], "leads": [{"description": str, "why_unconfirmed": str}]}. Write "title", "what", "significance" and "description" in output_language: "what" in one to four sentences, "significance" in one sentence. Keep quotations in their original language."""

READ_URL = dict(
    type="function",
    name="read_url",
    description="Retrieve a web page or PDF into the episode's sources and return a window of its text. Continue with next_start.",
    parameters=dict(
        type="object",
        properties=dict(url=dict(type="string"), start=dict(type="integer")),
        required=["url", "start"],
        additionalProperties=False,
    ),
    strict=True,
)

BUDGET_REACHED = "The research budget for this line is reached. Return the JSON now from what you have read."
TURNS_REACHED = "This pass has used its turns. Return the JSON now from what you have read."
