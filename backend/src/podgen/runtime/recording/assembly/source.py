from podgen.audio.synthesis import speech
from podgen.audio.synthesis.contracts import SparseDirection
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError

from ..contracts import Fragment, UtteranceSelection
from ..source import approved_source, import_fragment
from ..subjects import comparison_results
from .subject import merged_voices


def prepare_sources(journal, config, *, samples=None, outcomes=()):
    parts = comparison_results(
        journal, config.part_result_refs, **(dict(samples=samples) if samples is not None else {})
    )
    first = parts[0]

    def identity(p):
        return dict(
            profile=p["profile"],
            script_ref=p["source"]["source_script_ref"],
            speech_projection=p["source"].get("speech_projection"),
            script_hash=p["source"]["source_script_hash"],
            outcome_ref=p["source"]["outcome_ref"],
            direction=p["source"]["source"]["direction"],
        )

    if any(digest(identity(p)) != digest(identity(first)) for p in parts[1:]):
        raise ContractError("assembly_parts_profile_style_or_script_mismatch")
    outcome_ref = RuntimeRef.model_validate(first["source"]["outcome_ref"])
    descriptor = approved_source(journal, outcome_ref, outcomes)
    projection = first["source"].get(speech.KEY)
    full = import_fragment(
        Fragment(
            fragment_id="assembly-full-source",
            outcome_ref=outcome_ref,
            speech_projection=projection,
            selections=[
                UtteranceSelection(utterance_index=i)
                for i, _ in speech.spoken_rows(descriptor.outcome["output"], projection)
            ],
            direction=SparseDirection.model_validate(first["source"]["source"]["direction"]),
            speaker_voices=merged_voices(p["source"]["source"] for p in parts),
        ),
        descriptor,
    )
    selectors = [s for p in parts for s in p["source"]["selectors"]]
    utterances = [u for p in parts for u in p["source"]["source"]["utterances"]]
    from .coverage import coalesce

    selectors, utterances = coalesce(selectors, utterances)
    if selectors != full["selectors"] or utterances != full["source"]["utterances"]:
        raise ContractError("assembly_requires_full_ordered_utterance_coverage")
    return full, parts
