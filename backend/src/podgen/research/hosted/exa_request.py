"""Provider request for an Exa research question."""

from podgen.research.hosted.brief import brief
from podgen.research.hosted.contracts import EXA_AGENT
from podgen.research.instructions import read

INSTRUCTIONS = read("exa-question.md")


def _rows(*fields):
    return dict(
        type="array",
        items=dict(
            type="object",
            properties={field: dict(type="string") for field in fields},
            required=list(fields),
            additionalProperties=False,
        ),
    )


def request(config, payload):
    episode = payload.get("episode_assignment", {})
    task = dict(
        user_request=payload["user_request"],
        output_language=payload["output_language"],
        reason=payload.get("reason"),
        episode_assignment={
            k: episode[k]
            for k in ("title", "audience", "knowledge_cutoff", "required_topics", "excluded_topics")
            if episode.get(k)
        },
    )
    schema = dict(
        type="object",
        properties=dict(
            findings=_rows("title", "what", "significance", "url"),
            leads=_rows("description", "why_unconfirmed"),
        ),
        required=["findings", "leads"],
        additionalProperties=False,
    )
    return dict(
        kind=EXA_AGENT, body=dict(query=brief(config.instructions, task), effort="low", outputSchema=schema)
    )
