"""Explicit, versioned installation variants; retained presets remain unchanged."""

from podgen.domain.errors import ContractError


def variants(presets, languages):
    if not isinstance(languages, list) or any(v not in ("ru", "en") for v in languages):
        raise ContractError("unsupported_show_language")
    result = dict(presets)
    configured = {(p.config.output_language, p.config.format) for p in presets.values()}
    for language in languages:
        for original in presets.values():
            pair = language, original.config.format
            if pair in configured:
                continue
            derived = localize(original, language)
            if derived.id in result:
                raise ContractError("web_duplicate_preset")
            result[derived.id] = derived
            configured.add(pair)
    return result


def localize(preset, language):
    if language == preset.config.output_language:
        return preset
    if language not in ("ru", "en") or preset.config.settings.audio_profile.synthesis.provider != "gemini":
        raise ContractError("language_variant_not_supported_by_profile")
    from .casting.studio_voices import VOICES

    raw = preset.config.model_dump(mode="json")
    raw["output_language"] = language
    settings = raw["settings"]
    settings.pop("duration_reference", None)
    synthesis = settings["audio_profile"]["synthesis"]
    synthesis["output_language"] = language
    if synthesis["voice_id"] not in VOICES:
        synthesis["voice_id"] = "Kore"
    if settings.get("audio_verification"):
        settings["audio_verification"]["recognition"]["language"] = language
    if raw.get("hosts"):
        for index, host in enumerate(raw["hosts"]["hosts"]):
            if host["voice_id"] not in VOICES:
                host["voice_id"] = "Kore" if index == 0 else "Aoede"
        raw["hosts"]["speech_rate_basis"] = "inherited_estimate"
    elif language == "en":
        raw["speaker_label"] = "Alex"
    return type(preset)(
        preset.id + "~" + language + "-v1",
        preset.name + " (" + language + ")",
        type(preset.config).model_validate(raw),
        preset.long_episode_limits,
    )
