"""Bounded read-only provider discovery; no synthesis on catalog/sample requests."""

import os

import httpx

from podgen.domain.errors import ContractError

from . import catalog

BASE = "https://generativelanguage.googleapis.com/v1beta/voices"


class VoiceLibrary:
    def __init__(self, client=None, authorize=None, *, hosted=False, store=None):
        self.client = client
        self.authorize = authorize
        self.hosted = hosted
        self.store = store

    def _get(self, preset, suffix="", params=None):
        if self.hosted:
            raise ContractError("hosted_voice_discovery_disabled")
        if self.authorize is not None:
            self.authorize()
        profile = preset.config.settings.audio_profile
        if profile.synthesis.provider != "gemini":
            raise ContractError("voice_library_not_supported_for_profile")
        key = os.environ.get(profile.credential_env)
        if not key:
            raise ContractError("voice_library_credentials_missing")
        try:
            client = self.client or httpx.Client(
                timeout=30, follow_redirects=False, transport=httpx.HTTPTransport(retries=0)
            )
            try:
                with client.stream(
                    "GET", BASE + suffix, params=params, headers={"x-goog-api-key": key}
                ) as response:
                    if response.status_code != 200:
                        raise ContractError("voice_library_unavailable")
                    parts, length = [], 0
                    for chunk in response.iter_bytes():
                        length += len(chunk)
                        if length > 16 * 1024 * 1024:
                            raise ContractError("voice_library_response_too_large")
                        parts.append(chunk)
                import json

                return json.loads(b"".join(parts))
            finally:
                if self.client is None:
                    client.close()
        except (httpx.HTTPError, ValueError) as error:
            raise ContractError("voice_library_unavailable") from error

    def list(self, preset, *, search="", cursor=""):
        if self.hosted:
            voices, following = catalog.page(self.store, preset, search, cursor)
            return dict(items=[self.public(v) for v in voices], next_cursor=following, provider="gemini")
        if (
            preset.config.output_language == "en"
            and preset.config.settings.audio_profile.synthesis.provider == "gemini"
        ):
            from .studio_voices import rows

            return dict(
                items=[self.public(v) for v in rows(search)] if not cursor else [],
                next_cursor=None,
                provider="gemini",
            )
        params = dict(
            language_code={"ru": "ru-RU", "en": "en-US"}.get(
                preset.config.output_language, preset.config.output_language
            ),
            type="prebuilt",
            page_size=50,
            search=search,
        )
        if cursor:
            params["page_token"] = cursor
        body = self._get(preset, params=params)
        voices = [self.public(v) for v in body.get("voices", []) if v.get("type", "prebuilt") == "prebuilt"]
        if not cursor:
            from .studio_voices import rows

            known = {voice["id"] for voice in voices}
            voices.extend(self.public(v) for v in rows(search) if v["id"] not in known)
        return dict(items=voices, next_cursor=body.get("next_page_token"), provider="gemini")

    def get(self, preset, identity):
        from .studio_voices import rows

        if self.hosted:
            found, _ = catalog.page(self.store, preset, identities={identity})
            if not found:
                raise ContractError("voice_not_available")
            return found[0]
        if preset.config.settings.audio_profile.synthesis.provider == "gemini":
            studio = next((voice for voice in rows() if voice["id"] == identity), None)
            if studio is not None:
                return studio
        cursor = ""
        for _ in range(20):
            page = self.list(preset, cursor=cursor)
            found = next((voice for voice in page["items"] if voice["id"] == identity), None)
            if found is not None:
                return dict(
                    id=found["id"],
                    display_name=found["name"],
                    description=found["description"],
                    language_code=found["language"],
                    type="prebuilt",
                )
            cursor = page["next_cursor"]
            if not cursor:
                break
        raise ContractError("voice_not_available")

    @staticmethod
    def public(voice):
        return dict(
            id=voice["id"],
            name=voice.get("display_name") or voice["id"],
            description=voice.get("description", ""),
            language=voice.get("language_code"),
            gender=voice.get("gender"),
            has_sample=bool(voice.get("sample_audio")),
        )

    def validate(self, preset, cast, *, tx=None):
        provisioned = (
            {h.voice_id for h in preset.config.hosts.hosts}
            if preset.config.hosts
            else {preset.config.settings.audio_profile.synthesis.voice_id}
        )
        pending = {h.voice_id for h in cast.hosts} - provisioned
        if self.hosted:
            if not pending:
                return
            if tx is not None:
                return catalog.require_selection(tx, preset, pending)
            with self.store.repo.database.read_transaction() as tx:
                self.store.authorize(tx)
                catalog.require_selection(tx, preset, pending)
            return
        from .studio_voices import rows

        if preset.config.settings.audio_profile.synthesis.provider == "gemini":
            pending -= {v["id"] for v in rows()}
        cursor = ""
        for _ in range(20):
            if not pending:
                return
            page = self.list(preset, cursor=cursor)
            pending -= {v["id"] for v in page["items"]}
            cursor = page["next_cursor"]
            if not cursor:
                break
        if pending:
            raise ContractError("voice_not_available")
