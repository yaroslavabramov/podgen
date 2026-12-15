"""Shared cache revision schema test inputs and helpers."""

from podgen.runtime.evaluation import script_revision
from podgen.writing import prompt_cache
from podgen.writing.projection_versions import V9
from tests.revision_cases import reviews_for, scope


def manifest(pinned):
    result = dict(
        script_revision_contract=script_revision.VERSION,
        revision_response_schemas=script_revision.schemas(
            prompt_cache_layout=prompt_cache.VERSION if pinned else None
        ),
    )
    if pinned:
        result.update(
            behavior_profile="production/1",
            role_projection_version=V9,
            **{prompt_cache.KEY: prompt_cache.VERSION},
        )
    return result


def selections(mode):
    script = dict(
        utterances=[
            dict(speaker="A", text=text) for text in ("Opening. Another sentence.", "Middle clue.", "Ending.")
        ]
    )
    first, second = reviews_for(script, "Opening."), reviews_for(script, "Ending.", 2)
    if mode == "sequence":
        for reviews, index in ((first, 0), (second, 1)):
            reviews["reader"].update(
                recommendation="revise",
                revision_scope=scope(
                    "sequence",
                    sequence_ranges=[
                        dict(
                            anchors=[
                                dict(utterance_index=index, quote=script["utterances"][index]["text"]),
                                dict(
                                    utterance_index=index + 1, quote=script["utterances"][index + 1]["text"]
                                ),
                            ],
                            reason="Reorder this scene.",
                        )
                    ],
                ),
            )
    if mode == "structural":
        for reviews in (first, second):
            reviews["reader"]["revision_scope"] = scope("whole_episode")
    return script, script_revision.operation(script, first, 0), script_revision.operation(script, second, 1)
