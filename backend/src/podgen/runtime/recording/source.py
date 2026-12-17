"""Import exact evaluation-approved speech with both final reviews and stable source IDs."""

from uuid import UUID, uuid5

from podgen.audio.synthesis.contracts import SynthesisInput, SynthesisUtterance
from podgen.audio.synthesis.speech import spoken_text
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.private_journal.archive import ExecutionArchiveAdapter
from podgen.runtime.editorial.reading_validation import read_descriptor
from podgen.runtime.editorial.reading_workflow import outcome_ref


def outcome_index(outcomes):
    return {RuntimeRef.model_validate(value.binding["records"][0]["ref"]): value for value in outcomes}


def approved_source(journal, reference, descriptors):
    """Authorize a single approved script for one bounded group of selections."""
    writing = ExecutionArchiveAdapter(journal.repo, journal.project)
    descriptor = descriptors.get(reference)
    outcome = descriptor.outcome if descriptor is not None else writing.read(reference)
    if outcome.get("contract") != "independent-reading-outcome/1":
        raise ContractError("audio_source_is_not_native_outcome")
    run_id = UUID(outcome["run_id"])
    if reference != outcome_ref(run_id):
        raise ContractError("audio_source_is_not_native_outcome")
    if descriptor is None:
        descriptor = read_descriptor(writing, run_id, outcome=outcome)
    if descriptor is None or descriptor.outcome != outcome or outcome["status"] != "keep":
        raise ContractError("audio_source_not_evaluation_approved")
    descriptor.authorize(writing)
    if digest(outcome["output"]) != outcome["script_hash"]:
        raise ContractError("audio_source_script_hash_mismatch")
    return descriptor


def import_fragment(fragment, descriptor):
    outcome = descriptor.outcome
    script = outcome["output"]
    utterances, selectors = [], []
    previous = (-1, -1)
    script_id = UUID(outcome["script_ref"]["record_id"])
    for selection in fragment.selections:
        index = selection.utterance_index
        if index >= len(script["utterances"]):
            raise ContractError("audio_fragment_utterance_outside_script")
        row = script["utterances"][index]
        text = spoken_text(row["text"], fragment.speech_projection)
        start, end = selection.start_char, selection.end_char or len(text)
        if not 0 <= start < end <= len(text) or (index, start) < previous:
            raise ContractError("audio_fragment_ranges_invalid_or_overlapping")
        previous = (index, end)
        uid = uuid5(script_id, f"utterance:{index}")
        utterances.append(SynthesisUtterance(utterance_id=uid, speaker=row["speaker"], text=text[start:end]))
        selectors.append(dict(utterance_id=str(uid), utterance_index=index, char_start=start, char_end=end))
    speakers = {utterance.speaker for utterance in utterances}
    voices = {speaker: voice for speaker, voice in fragment.speaker_voices.items() if speaker in speakers}
    if fragment.speaker_voices and set(voices) != speakers:
        raise ContractError("audio_fragment_speaker_voice_missing")
    source = SynthesisInput(
        utterances=utterances,
        direction=fragment.direction,
        speaker_voices=voices,
        output_language=descriptor.output_language,
    )
    return dict(
        contract="evaluation-audio-source/1",
        purpose="evaluation",
        semantic_acceptance=False,
        production_ready=False,
        outcome_ref=fragment.outcome_ref.model_dump(mode="json"),
        source_script_ref=outcome["script_ref"],
        source_script_hash=outcome["script_hash"],
        reading_refs=outcome["reading_refs"],
        selectors=selectors,
        **(dict(speech_projection=fragment.speech_projection) if fragment.speech_projection else {}),
        source=source.model_dump(mode="json"),
    )
