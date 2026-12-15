from podgen.audio.synthesis import speech
from podgen.audio.synthesis.contracts import SparseDirection
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError

from ..contracts import Fragment, UtteranceSelection
from ..source import import_fragment
from ..subjects import comparison_results, synthesis_part
from .subject import merged_voices


def prepare_sources(journal, config, *, samples=None, outcomes=()):
    parts = (
        comparison_results(
            journal, config.part_result_refs, **(dict(samples=samples) if samples is not None else {})
        )
        if config.contract == "audio-evaluation-assembly/1"
        else [synthesis_part(journal, b) for b in config.bindings]
    )
    if config.contract == "audio-evaluation-assembly/2":
        validate_replacements(journal, config)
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
    outcome = journal.base.read(outcome_ref)
    projection = first["source"].get(speech.KEY)
    full = import_fragment(
        journal,
        Fragment(
            fragment_id="assembly-full-source",
            outcome_ref=outcome_ref,
            speech_projection=projection,
            selections=[
                UtteranceSelection(utterance_index=i)
                for i, _ in speech.spoken_rows(outcome["output"], projection)
            ],
            direction=SparseDirection.model_validate(first["source"]["source"]["direction"]),
            speaker_voices=merged_voices(p["source"]["source"] for p in parts),
        ),
        {RuntimeRef.model_validate(value.binding["records"][0]["ref"]): value for value in outcomes},
    )
    selectors = [s for p in parts for s in p["source"]["selectors"]]
    utterances = [u for p in parts for u in p["source"]["source"]["utterances"]]
    from .coverage import coalesce

    selectors, utterances = coalesce(selectors, utterances)
    if selectors != full["selectors"] or utterances != full["source"]["utterances"]:
        raise ContractError("assembly_requires_full_ordered_utterance_coverage")
    return full, parts


def validate_replacements(journal, config):
    from ..subject_contracts import SynthesisPart
    from ..subjects import audio_subject
    from .legacy_repair import resolve

    parent = audio_subject(journal, config.parent_subject)
    if config.parent_subject.kind == "comparison_result":
        old = [SynthesisPart(kind="comparison_result", ref=config.parent_subject.ref)]
    elif config.parent_subject.kind == "assembly":
        old = [
            SynthesisPart(
                kind=p.get("source_kind", "comparison_result"),
                ref=RuntimeRef.model_validate(p["source_result_ref"]),
            )
            for p in parent["result"]["frame_map"]
        ]
    else:
        raise ContractError("legacy_assembly_requires_legacy_parent")
    if len(old) != len(config.bindings):
        raise ContractError("replacement_must_preserve_original_fragment_boundaries")
    for before, after in zip(old, config.bindings, strict=True):
        if before == after:
            continue
        if after.kind != "repair_part":
            raise ContractError("replacement_requires_historical_repair_part")
        part = resolve(journal, after.ref)
        if part["result"]["parent_subject"] != config.parent_subject.model_dump(mode="json") or part[
            "result"
        ]["parent_part"] != before.model_dump(mode="json"):
            raise ContractError("replacement_repair_is_for_different_parent_or_fragment")
