"""The single show-to-production compiler used by episodes and auditions."""

from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.errors import ContractError
from podgen.writing.hosts import ShowHosts
from podgen.writing.prompts.text import text as prompt_text

from .contracts import CastInput
from .presets import MANNERS, RELATIONSHIPS

KNOWLEDGE = prompt_text("cast", "listener.knowledge")
MANNER_TEXT = {item["id"]: item["description"] for item in MANNERS}
RELATIONSHIP_TEXT = {item["id"]: item["description"] for item in RELATIONSHIPS}
DIALOGUE_MANNERS = {"teller": "dry", "listener": "journalist"}


def default_cast(preset):
    hosts = preset.config.hosts
    if hosts:
        synthesis = preset.config.settings.audio_profile.synthesis
        teller_voice = hosts.host("teller").voice_id
        if (
            synthesis.provider == "gemini"
            and synthesis.output_language == "ru"
            and teller_voice == "ru-ru-concierge-1"
            and hosts.host("listener").voice_id != "Puck"
        ):
            teller_voice = "Puck"
        return CastInput(
            hosts=[
                dict(
                    id=f"host-{i + 1}",
                    name=h.display_name,
                    voice_id=teller_voice if h.role == "teller" else h.voice_id,
                    role=h.role,
                    manner=MANNER_TEXT[DIALOGUE_MANNERS[h.role]],
                    manner_preset=DIALOGUE_MANNERS[h.role],
                )
                for i, h in enumerate(hosts.hosts)
            ],
            relationship=RELATIONSHIP_TEXT["longtime_colleagues"],
            relationship_preset="longtime_colleagues",
        )
    return CastInput(
        hosts=[
            dict(
                id="host-1",
                name=preset.config.speaker_label,
                voice_id=preset.config.settings.audio_profile.synthesis.voice_id,
                role="teller",
                manner=MANNER_TEXT["thoughtful"],
                manner_preset="thoughtful",
            )
        ],
        relationship=prompt_text("cast", "relationship.solo"),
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
    cast = value.model_copy(deep=True)
    for host in cast.hosts:
        if host.manner_preset and host.manner != MANNER_TEXT[host.manner_preset]:
            host.manner_preset = None
    if cast.relationship_preset and cast.relationship != RELATIONSHIP_TEXT[cast.relationship_preset]:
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
    preset,
    show,
    *,
    run_id,
    topic,
    minutes,
    cutoff,
    storyteller_id=None,
    writing_max_cost_usd=None,
    max_research_jobs=None,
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
    if storyteller_id is not None:
        _select_storyteller(hosts, storyteller_id, inherited=not show.get("cast"))
    title = show.get("name")
    if hosts and title and hosts.get("show_title") != title:
        hosts["show_title"] = title
        hosts["revision_id"] = str(uuid5(UUID(hosts["revision_id"]), "show-title/1:" + title))
    return preset.config.model_validate(raw)


def _select_storyteller(hosts, identity, *, inherited):
    """Assign episode roles on the compiled show, never on a new pair of suggested hosts."""
    if not hosts:
        raise ContractError("episode_storyteller_unavailable")
    # The picker addresses preset hosts by position. Their recording IDs may be arbitrary.
    pair = {
        (f"host-{i}" if inherited else host["speaker_id"]): host for i, host in enumerate(hosts["hosts"], 1)
    }
    if identity not in pair:
        raise ContractError("episode_storyteller_unavailable")
    if pair[identity]["role"] == "teller":
        return
    if inherited:
        # The provisioned situation can name the original teller explicitly.
        hosts["situation"] = RELATIONSHIP_TEXT["colleagues"]
    for key, host in pair.items():
        host["role"] = "teller" if key == identity else "listener"
        host["knowledge_boundary"] = None if key == identity else KNOWLEDGE
    hosts["speech_rate_basis"] = "inherited_estimate"
    hosts["revision_id"] = str(uuid5(UUID(hosts["revision_id"]), "storyteller:" + identity))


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
