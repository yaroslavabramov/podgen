"""Shared audio evaluation test inputs and helpers."""

from uuid import uuid4

from podgen.audio.synthesis.registry import adapter
from tests.audio_cases import MemoryJournal, config, response, signal, source


class Transport:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def submit(self, request, credential):
        self.calls += 1
        if self.fail:
            raise RuntimeError("acknowledgement lost")
        return response(request.provider, signal())


def fixture(monkeypatch, *, journal=None):
    if journal is None:
        journal = MemoryJournal()
    settings = config()
    candidate = settings.profile
    speech = source()
    request = adapter("elevenlabs").prepare(candidate.synthesis, speech)
    src = journal.put(
        "source", dict(source=speech.model_dump(mode="json"), source_script_hash="test-binding")
    )
    settings = settings.model_copy(
        update={"fragments": [f.model_copy(update={"outcome_ref": src}) for f in settings.fragments]}
    )
    cell = dict(
        cell_id=str(uuid4()),
        profile_id=candidate.profile_id,
        fragment_id="fragment-0",
        request=request.model_dump(mode="json"),
        source_ref=src.model_dump(mode="json"),
    )
    manifest = dict(
        configuration=settings.model_dump(mode="json"),
        configuration_hash="fixture-hash",
        cells=[cell],
        source_refs=dict(fragment=src.model_dump(mode="json")),
    )
    journal.put("manifest", manifest)
    monkeypatch.setenv("TEST_SYNTHESIS_KEY", "not-persisted")
    return journal, settings, manifest, cell


def prepared(monkeypatch):
    from podgen.runtime.recording import results

    journal, config, manifest, cell = fixture(monkeypatch)
    monkeypatch.setattr(results, "tools", lambda: dict(ffmpeg="fixture", ffprobe="fixture"))
    metrics = dict(full_decode=True, integrated_lufs=-20, true_peak_dbtp=-2, sample_rate_hz=24000, channels=1)
    monkeypatch.setattr(results, "decode", lambda audio: (b"original-pcm", metrics))
    return journal, config, manifest, cell
