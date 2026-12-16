"""Bounded PCM waveform derivation and saved script timing for the exact master.

Only RMS values are reused, by audio content and versioned algorithm. Public
reads resolve and authorize the current master first. No model/provider calls,
permission cache, estimated speech timings or whole-recording PCM allocation.
"""

import json

from podgen.audio.media.waveform import ALGORITHM, waveform
from podgen.domain.contracts.common import BlobRef

from . import waveform_cache
from .media_access import episode_recording


def describe(store, identity, revision):
    with episode_recording(store, identity, revision) as recording:
        source, subject = recording.source, recording.subject
        source.authorize()
    result = subject["result"].get("waveform")
    if result and result["algorithm"] == ALGORITHM:
        waveform_cache.check_available(source)
    else:
        # Only archived masters predating indexed assembly need a cold read.
        result = waveform_cache.load(source, ALGORITHM, waveform)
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
