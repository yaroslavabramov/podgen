"""Explicit short voice auditions through the native synthesis attempt/receipt owner.

This input is a product-authored sample, not an independently accepted episode.
It never enters production assembly or claims a factual reading.
"""

from typing import Literal
from uuid import uuid5

from podgen.audio.media.processing import tools
from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.audio.synthesis.registry import adapter
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import Contract, DecimalString
from podgen.domain.errors import Conflict

from .attempts import OperationLedger, execute_sample
from .contracts import VoiceCandidate

TEXT = "Привет! Это короткая проба голоса. Послушайте, как звучат спокойное объяснение, вопрос и небольшая пауза. Ну что, начнём нашу историю?"


class VoiceSampleConfig(Contract):
    contract: Literal["voice-sample/1"] = "voice-sample/1"
    profile: VoiceCandidate
    source: SynthesisInput
    max_cost_usd: DecimalString
    max_attempts: Literal[1] = 1
    loudness_lufs: float = -20
    true_peak_dbtp: float = -1

    @property
    def profiles(self):
        return [self.profile]


def prepare(journal, config):
    raw = config.model_dump(mode="json")
    saved = journal.get("manifest")
    if saved:
        if saved["configuration_hash"] != digest(raw):
            raise Conflict("voice_sample_configuration_changed")
        return saved
    source = journal.put(
        "voice-source",
        dict(
            contract="voice-audition-source/1",
            source=config.source.model_dump(mode="json"),
            purpose="voice_audition",
            production_ready=False,
        ),
    )
    request = adapter(config.profile.synthesis.provider).prepare(config.profile.synthesis, config.source)
    cell = dict(
        cell_id=str(uuid5(journal.run_id, "voice-sample")),
        profile_id=config.profile.profile_id,
        fragment_id="voice-sample",
        source_ref=source.model_dump(mode="json"),
        request=request.model_dump(mode="json"),
    )
    manifest = dict(
        contract="voice-sample-manifest/1",
        configuration=raw,
        configuration_hash=digest(raw),
        actor_id=str(journal.repo.actor_id),
        cells=[cell],
        source_refs={"voice-sample": source.model_dump(mode="json")},
        tool_versions=tools(),
        expected_samples=1,
        production_ready=False,
    )
    journal.put("manifest", manifest)
    return manifest


def run(journal, config, transport):
    with journal.lock():
        manifest = prepare(journal, config)
        ledger = OperationLedger(journal, manifest)
        return execute_sample(
            journal, manifest, manifest["cells"][0], config, transport, operation_ledger=ledger
        )
