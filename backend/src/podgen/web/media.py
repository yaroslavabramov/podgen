"""Read the waveform and script timings published with the exact master."""

import json

from podgen.audio.media.waveform import ALGORITHM
from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.persistence.read_authorization import object_io

from .media_access import episode_recording


def describe(store, identity, revision):
    with episode_recording(store, identity, revision) as recording:
        source, subject = recording.source, recording.subject
        source.authorize()
    result = subject["result"].get("waveform")
    if not result or result["algorithm"] != ALGORITHM:
        raise ContractError("master_waveform_unavailable")
    with object_io(source.repo):
        source.repo.objects.check_available(source.project, source.blob)
    utterances = subject["source"]["source"]["utterances"]
    starts = {}
    timeline_ref = subject["result"].get("timeline_blob")
    if timeline_ref:
        timeline = json.loads(
            recording.journal.base.read_blob(source.reference, BlobRef.model_validate(timeline_ref))
        )
        for unit in timeline["units"]:
            for span in unit["script_ranges"]:
                index = span["utterance_index"]
                starts[index] = min(
                    starts.get(index, float("inf")), unit["start_frame"] / result["sample_rate"]
                )
    names = {
        h["speaker_id"]: h["display_name"]
        for h in (recording.configuration.get("hosts") or {}).get("hosts", [])
    }
    source.authorize()
    return dict(
        audio_sha256=source.blob.sha256,
        duration=result["duration"],
        peaks=result["peaks"],
        utterances=[
            dict(u, speaker=names.get(u["speaker"], u["speaker"]), start_seconds=starts.get(i))
            for i, u in enumerate(utterances)
        ],
    )
