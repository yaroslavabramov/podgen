"""Open research reports, archived commissions and script-bound evidence checks."""

from podgen.research.instructions import read
from podgen.research.instructions import text as research_text

BOUND_INSTRUCTIONS = read("line-bound-question.md")

READ_URL = dict(
    type="function",
    name="read_url",
    description=research_text("line", "read_url"),
    parameters=dict(
        type="object",
        properties=dict(ref=dict(type="string")),
        required=["ref"],
        additionalProperties=False,
    ),
    strict=True,
)

BUDGET_REACHED = research_text("line", "budget_reached")
TURNS_REACHED = research_text("line", "turns_reached")
