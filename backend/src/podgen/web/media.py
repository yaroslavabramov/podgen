"""Bounded PCM waveform derivation and saved script timing for the exact master.

Only RMS values are reused, by audio content and versioned algorithm. Public
reads resolve and authorize the current master first. No model/provider calls,
permission cache, estimated speech timings or whole-recording PCM allocation.
"""

import json
import wave

import numpy as np

from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.persistence.database import json_text, one, query

from .content import master

ALGORITHM = "pcm-rms-256/1"


def waveform(path):
    with wave.open(str(path), "rb") as pcm:
        width, channels, rate, frames = (
            pcm.getsampwidth(),
            pcm.getnchannels(),
            pcm.getframerate(),
            pcm.getnframes(),
        )
        if width not in (1, 2, 3, 4) or not frames:
            raise ContractError("unsupported_waveform_pcm")
        peaks = []
        for index in range(256):
            count = (index + 1) * frames // 256 - index * frames // 256
            total, samples_count = 0.0, 0
            while count:
                chunk = min(count, 65536)
                raw = pcm.readframes(chunk)
                if len(raw) != chunk * width * channels:
                    raise ContractError("blob_integrity_error")
                if width == 3:
                    b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
                    samples = b[:, 0] | b[:, 1] << 8 | b[:, 2] << 16
                    samples = (samples ^ 0x800000) - 0x800000
                elif width == 1:
                    samples = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
                else:
                    samples = np.frombuffer(raw, dtype=f"<i{width}")
                floating = samples.astype(np.float64)
                total += float(np.sum(floating * floating))
                samples_count += samples.size
                count -= chunk
            peaks.append(float(np.sqrt(total / samples_count)) if samples_count else 0)
        largest = max(peaks) or 1
        return dict(duration=frames / rate, sample_rate=rate, peaks=[round(p / largest, 5) for p in peaks])


def describe(repo, project, row):
    audio, binding, subject = master(repo, project, row)
    blob = BlobRef.model_validate(subject["audio_blob"])
    path = repo.objects._path(project, blob.storage_key)
    if path.stat().st_size != blob.byte_length:
        raise ContractError("blob_integrity_error")
    # Serialize only derivation of this immutable content, never provider work.
    with repo.database.transaction() as tx:
        repo.authorize_project(tx, project)
        query(
            tx,
            "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
            key=f"waveform:{project}:{blob.sha256}:{ALGORITHM}",
        )
        saved = one(
            tx,
            "SELECT payload FROM web_audio_waveforms WHERE project_id=:p AND audio_sha256=:s AND algorithm=:v",
            p=project,
            s=blob.sha256,
            v=ALGORITHM,
        )
        if saved:
            result = saved["payload"]
        else:
            result = waveform(path)
            query(
                tx,
                "INSERT INTO web_audio_waveforms(project_id,audio_sha256,algorithm,payload) VALUES(:p,:s,:v,CAST(:body AS jsonb))",
                p=project,
                s=blob.sha256,
                v=ALGORITHM,
                body=json_text(result),
            )
    utterances = subject["source"]["source"]["utterances"]
    starts = {}
    timeline_ref = subject["result"].get("timeline_blob")
    if timeline_ref:
        timeline = json.loads(audio.base.read_blob(binding.ref, BlobRef.model_validate(timeline_ref)))
        for unit in timeline["units"]:
            for span in unit["script_ranges"]:
                index = span["utterance_index"]
                starts[index] = min(
                    starts.get(index, float("inf")), unit["start_frame"] / result["sample_rate"]
                )
    names = {
        h["speaker_id"]: h["display_name"]
        for h in (row.get("configuration", {}).get("hosts") or {}).get("hosts", [])
    }
    return dict(
        audio_sha256=blob.sha256,
        duration=result["duration"],
        peaks=result["peaks"],
        utterances=[
            dict(u, speaker=names.get(u["speaker"], u["speaker"]), start_seconds=starts.get(i))
            for i, u in enumerate(utterances)
        ],
    )
