"""Versioned task for one focused research line; the run's reader binds every quotation."""

VERSION = "line-research-instructions/1"

INSTRUCTIONS = """You research one line of a podcast episode. The payload gives the episode assignment, the line to investigate with the reason it is needed, and what is already known.

Find additional concrete material for this line: particular people, texts, objects, cases, events, disputes and their outcomes, each of which a narrator could tell as a short scene or point. Prefer primary texts and specialist scholarship; use encyclopedias and popular articles to locate them. Do not report material already known unless you add something new to it.

Before searching, list the distinct kinds of evidence this line can have: texts of different genres, legal and official documents, inscriptions and objects, historical accounts, later scholarship and its disputes. Investigate each kind that applies, with several searches each, and do not stop after the first productive kind. A kind may turn out to have nothing new; say so in leads.

Search with web_search. Open every page you intend to cite with read_url and read the relevant passage; a search result alone is not evidence. Each finding needs a short quotation copied exactly from text returned by read_url, with its URL. Note a real disagreement or doubt about a finding in one sentence. Stop when every applicable kind has been searched and further searching mainly repeats what you already have.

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
