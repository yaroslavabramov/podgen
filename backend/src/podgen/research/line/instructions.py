"""Open research reports, archived commissions and script-bound evidence checks."""

from podgen.research.instructions import read
from podgen.research.instructions import text as research_text

VERSION = "line-research-instructions/1"

BOUND_VERSION = "line-research-bound-question/1"

BOUND_INSTRUCTIONS = read("line-bound-question.md")

READ_URL = dict(
    type="function",
    name="read_url",
    description=research_text("line", "read_url"),
    parameters=dict(
        type="object",
        properties=dict(url=dict(type="string"), start=dict(type="integer")),
        required=["url", "start"],
        additionalProperties=False,
    ),
    strict=True,
)

BUDGET_REACHED = research_text("line", "budget_reached")
TURNS_REACHED = research_text("line", "turns_reached")
