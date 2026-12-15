"""Provider request for an Exa research question."""

from podgen.research.hosted.brief import brief
from podgen.research.hosted.contracts import EXA_AGENT

INSTRUCTIONS = """Investigate one specific question for a nonfiction podcast. The reason explains which decision the answer should inform. Use the episode assignment for context.

Find the most direct evidence. Read the relevant passages of original documents, firsthand accounts or specialist studies. Check an alternative account if a disagreement could change the answer. Stop when you can answer the question or the available evidence runs out.

Summarize each finding in your own words. In what, describe the concrete evidence. In significance, explain how it bears on the question. Give the direct URL of the supporting document. Keep unresolved questions and limitations in leads. Leave findings empty if no source answers the question. Write in output_language and preserve URLs exactly."""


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
