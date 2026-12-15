"""Shared bound research orders test inputs and helpers."""

from podgen.domain.canonical import digest
from podgen.research.materials.orders import KEY, VERSION


def request():
    anchors = [dict(utterance_index=1, quote="one and the same"), dict(utterance_index=0, quote="Before.")]
    script = dict(utterances=[dict(speaker="A", text=t) for t in ["Before.", "one and the same", "After."]])
    args = dict(
        question="Verify the comparison.",
        reason="Check the actual statement.",
        anchors=anchors,
        research_contract="targeted-script-context/1",
        **{KEY: VERSION},
        script_context=dict(
            script_hash=digest(script),
            anchors=anchors,
            utterances=[dict(utterance_index=i, **row) for i, row in enumerate(script["utterances"])],
        ),
    )
    return args
