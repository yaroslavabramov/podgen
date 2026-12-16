"""Shared catalog publication. Browsers only read; operator builds reuse native receipts."""

from urllib.parse import quote
from uuid import UUID, uuid5

from podgen.audio.media.processing import VERSION as PROCESSING
from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.audio.synthesis.registry import adapter
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.dispatch import bind
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, query
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.voice_samples import TEXT, VoiceSampleConfig, run

from ..media_access import AudioSource
from . import catalog

VERSION = "voice-catalog-sample/1"
TEXTS = {
    "ru": TEXT,
    "en": "Hello! This is a short voice sample. Listen to a calm explanation, a question, and a brief pause. Shall we begin our story?",
}


def specification(web, preset, voice_id):
    original = preset.config.settings.audio_profile
    raw = original.model_dump(mode="json")
    raw["synthesis"]["voice_id"] = voice_id
    profile = type(original).model_validate(raw)
    language = preset.config.output_language
    text = TEXTS[language]
    source = SynthesisInput(
        output_language=language, utterances=[dict(utterance_id=UUID(int=0), speaker="Host", text=text)]
    )
    request = adapter(profile.synthesis.provider).prepare(profile.synthesis, source)
    # Display names, preset IDs, rates and actor membership are not audio identity.
    key = digest(
        dict(
            version=VERSION,
            request=request.model_dump(mode="json"),
            processing=PROCESSING,
            loudness_lufs=-20,
            true_peak_dbtp=-1,
        )
    )
    identity = uuid5(web.project, VERSION + ":" + key)
    source = SynthesisInput(
        output_language=language,
        utterances=[dict(utterance_id=uuid5(identity, "sample-text"), speaker="Host", text=text)],
    )
    return (
        key,
        identity,
        VoiceSampleConfig(profile=profile, source=source, max_cost_usd=profile.reservation_usd),
    )


class VoiceSamples:
    def __init__(self, web):
        self.web = web

    def authorize(self, *, write=False):
        with self.web.repo.database.read_transaction() as tx:
            self.web.authorize(tx, write=write)

    def rows(self, keys):
        if len(keys) > 100:
            raise ContractError("voice_sample_batch_too_large")
        with self.web.repo.database.read_transaction() as tx:
            self.web.authorize(tx)
            if self.web.hosted:
                return catalog.lookup(tx, keys)
            return {
                r["sample_key"]: dict(r)
                for r in query(
                    tx,
                    "SELECT * FROM web_voice_samples WHERE project_id=:p AND sample_key=ANY(CAST(:keys AS text[]))",
                    p=self.web.project,
                    keys=list(keys),
                ).mappings()
            }

    def attach(self, preset, items):
        keys = [specification(self.web, preset, item["id"])[0] for item in items]
        saved = self.rows(keys)
        prefix = f"/api/workspaces/{self.web.project}" if self.web.hosted else "/api"
        return [
            dict(
                item,
                has_sample=key in saved,
                sample_url=(
                    f"{prefix}/voices/{quote(item['id'], safe='')}/sample?preset={quote(preset.id, safe='')}"
                    if key in saved
                    else None
                ),
            )
            for item, key in zip(items, keys, strict=True)
        ]

    def source(self, preset, voice_id):
        key, _, _ = specification(self.web, preset, voice_id)
        saved = self.rows([key]).get(key)
        if saved is None:
            raise Conflict("voice_sample_not_prepared")
        if saved["voice_id"] != voice_id:
            raise AccessDenied()
        web, repo = self.web, self.web.repo
        if web.hosted:
            repo = Repository(repo.database, repo.objects, saved["published_by"], purpose="evaluation")

        def check(tx):
            web.authorize(tx)
            if web.hosted and catalog.lookup(tx, [key]).get(key) != saved:
                raise AccessDenied()

        return AudioSource(
            repo,
            saved["project_id"],
            RuntimeRef.model_validate(saved["result_ref"]),
            BlobRef.model_validate(saved["audio_blob"]),
            check,
        )

    def ensure(self, preset, voice_id, transport):
        if self.web.hosted:
            raise AccessDenied()
        self.authorize(write=True)
        key, identity, spec = specification(self.web, preset, voice_id)
        saved = self.rows([key]).get(key)
        if saved:
            return dict(status="reused", sample_key=key, cost_usd="0")
        audio = AudioJournal(self.web.repo, self.web.project, identity)
        retained = audio.get("manifest")
        if retained:
            # Resume exact saved provider configuration; never rewrite archived requests.
            spec = VoiceSampleConfig.model_validate(retained["configuration"])
        with bind(lambda *_: self.authorize(write=True)):
            result = run(audio, spec, transport)
        if result.result_ref is None:
            raise ContractError("voice_catalog_sample_" + result.status)
        return self.publish(preset, voice_id, audio, result)

    def publish(self, preset, voice_id, audio, result):
        """Publish only a complete native result for this exact synthesis request."""
        if self.web.hosted:
            raise AccessDenied()
        key, _, spec = specification(self.web, preset, voice_id)
        manifest = audio.get("manifest")
        expected = adapter(spec.profile.synthesis.provider).prepare(spec.profile.synthesis, spec.source)
        if (
            audio.project != self.web.project
            or manifest is None
            or len(manifest["cells"]) != 1
            or manifest["cells"][0]["request"] != expected.model_dump(mode="json")
            or result.result_ref is None
        ):
            raise ContractError("voice_sample_request_binding_mismatch")
        ref = RuntimeRef.model_validate(result.result_ref)
        value = audio.base.read(ref)
        if (
            value.get("contract") != "audio-sample-result/1"
            or value["cell_id"] != manifest["cells"][0]["cell_id"]
        ):
            raise ContractError("voice_sample_result_binding_mismatch")
        blob = BlobRef.model_validate(value["blind_audio_blob"])
        with self.web.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            query(
                tx,
                """INSERT INTO web_voice_samples(project_id,sample_key,voice_id,audio_run_id,result_ref,audio_blob)
              VALUES(:p,:k,:v,:r,CAST(:ref AS jsonb),CAST(:blob AS jsonb)) ON CONFLICT DO NOTHING""",
                p=self.web.project,
                k=key,
                v=voice_id,
                r=audio.run_id,
                ref=json_text(ref.model_dump(mode="json")),
                blob=json_text(blob.model_dump(mode="json")),
            )
        return dict(status="prepared", sample_key=key, cost_usd=str(result.committed_usd))
