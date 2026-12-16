"""The single show-to-production compiler used by episodes and auditions."""

from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.writing.hosts import ShowHosts

from .contracts import CastInput

KNOWLEDGE = "An educated adult who hears this story for the first time. Specific names, dates and technical facts come from the storyteller."


def default_cast(preset):
    from .presets import MANNERS, RELATIONSHIPS

    manners = {item["id"]: item["description"] for item in MANNERS}
    relation = next(item for item in RELATIONSHIPS if item["id"] == "colleagues")
    hosts = preset.config.hosts
    if hosts:
        return CastInput(
            hosts=[
                dict(
                    id=f"host-{i + 1}",
                    name=h.display_name,
                    voice_id=h.voice_id,
                    role=h.role,
                    manner=manners["thoughtful" if h.role == "teller" else "curious"],
                    manner_preset="thoughtful" if h.role == "teller" else "curious",
                )
                for i, h in enumerate(hosts.hosts)
            ],
            relationship=relation["description"],
            relationship_preset=relation["id"],
        )
    return CastInput(
        hosts=[
            dict(
                id="host-1",
                name=preset.config.speaker_label,
                voice_id=preset.config.settings.audio_profile.synthesis.voice_id,
                role="teller",
                manner=manners["thoughtful"],
                manner_preset="thoughtful",
            )
        ],
        relationship="The narrator addresses the audience.",
    )


def normalize(preset, value):
    cast = CastInput.model_validate(value) if value else default_cast(preset)
    require_format(preset, cast)
    return clean_suggestions(cast)


def require_format(preset, cast):
    if len(cast.hosts) != (2 if preset.config.format == "dialogue" else 1):
        raise ContractError("cast_does_not_match_show_format")


def clean_suggestions(value):
    """Canonical show fields do not depend on the current catalogue."""
    # An edited suggestion is custom; never preserve a misleading preset badge.
    from .presets import MANNERS, RELATIONSHIPS

    cast = value.model_copy(deep=True)
    for host in cast.hosts:
        if host.manner_preset and host.manner != next(
            p["description"] for p in MANNERS if p["id"] == host.manner_preset
        ):
            host.manner_preset = None
    if cast.relationship_preset and cast.relationship != next(
        p["description"] for p in RELATIONSHIPS if p["id"] == cast.relationship_preset
    ):
        cast.relationship_preset = None
    return cast


def semantics(cast):
    value = cast.model_dump(mode="json") if isinstance(cast, CastInput) else cast
    return dict(
        version=value["version"],
        relationship=value["relationship"],
        hosts=[
            {key: host[key] for key in ("id", "name", "voice_id", "role", "manner")}
            for host in value["hosts"]
        ],
    )


def compile_production(
    preset, show, *, run_id, topic, minutes, cutoff, writing_max_cost_usd=None, max_research_jobs=None
):
    raw = preset.config.model_dump(mode="json")
    if max_research_jobs is not None:
        raw["settings"]["max_research_jobs"] = max_research_jobs
    if writing_max_cost_usd is not None:
        raw["settings"]["writing_max_cost_usd"] = writing_max_cost_usd
    seconds = minutes * 60
    raw.update(
        run_id=str(run_id),
        topic=topic,
        audience=show["audience"],
        knowledge_cutoff=cutoff,
        min_seconds=int(seconds * 0.9),
        target_seconds=seconds,
        max_seconds=int(seconds * 1.1),
    )
    if show.get("cast"):
        _apply_cast(raw, preset, show["cast"])
    hosts = raw.get("hosts")
    title = show.get("name")
    if hosts and title and hosts.get("show_title") != title:
        hosts["show_title"] = title
        hosts["revision_id"] = str(uuid5(UUID(hosts["revision_id"]), "show-title/1:" + title))
    return preset.config.model_validate(raw)


def _apply_cast(raw, preset, value):
    cast = normalize(preset, value)
    original_voice = raw["settings"]["audio_profile"]["synthesis"]["voice_id"]
    raw["settings"]["audio_profile"]["synthesis"]["voice_id"] = cast.hosts[0].voice_id
    if cast.hosts[0].voice_id != original_voice:
        raw["settings"].pop("duration_reference", None)
    if len(cast.hosts) == 2:
        raw["hosts"] = ShowHosts(
            revision_id=uuid5(preset.config.hosts.revision_id, "show-cast:" + digest(semantics(cast))),
            situation=cast.relationship,
            words_per_second=preset.config.hosts.words_per_second,
            speech_rate_basis="inherited_estimate",
            hosts=[
                dict(
                    speaker_id=h.id,
                    display_name=h.name,
                    voice_id=h.voice_id,
                    role=h.role,
                    character=h.manner,
                    knowledge_boundary=KNOWLEDGE if h.role == "listener" else None,
                )
                for h in cast.hosts
            ],
        ).model_dump(mode="json")
    else:
        raw["speaker_label"] = cast.hosts[0].name
        # Solo manner travels through the assignment's speaker function, too.
        raw["narrator_character"] = cast.hosts[0].manner
