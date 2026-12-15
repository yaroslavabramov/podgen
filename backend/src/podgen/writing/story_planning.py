"""Plan the story without its tellers: the show's hosts and their number are chosen when it is told."""

from podgen.domain.errors import ContractError

KEY = "story_planning"
VERSION = "story-planning/1"
NARRATOR = "Narrator"


def validate(version):
    if version not in (None, VERSION):
        raise ContractError("unsupported_story_planning")
    return version


def from_manifest(manifest):
    return validate(manifest.get(KEY))


def applies(stage, version):
    return version is not None and stage.startswith("plan")


def format_for(stage, format, version):
    """Planning roles read the solo brief; their instructions never describe a conversation."""
    return "solo" if applies(stage, version) else format


def assignment(view, version):
    """A dialogue is planned as a solo story: one narrator, no host's character, no number of hosts."""
    if version is None or view["format"] != "dialogue":
        return view
    first = view["speakers"][0]
    narrator = dict(label=first["label"], function=NARRATOR, speech_register=first["speech_register"])
    return dict(view, format="solo", speakers=[narrator])


def speaker_labels(labels, version):
    return tuple(labels[:1]) if version is not None else tuple(labels)
