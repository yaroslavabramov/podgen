"""Versioned manner/relationship suggestions, never turn-frequency instructions."""

from podgen.writing.prompts.text import text as prompt_text

MANNERS = [
    dict(
        id="dry",
        name="Calm with dry humor",
        description=prompt_text("cast", "manner.dry"),
    ),
    dict(
        id="journalist",
        name="Quick, direct journalist",
        description=prompt_text("cast", "manner.journalist"),
    ),
    dict(
        id="thoughtful",
        name="Calm and thoughtful",
        description=prompt_text("cast", "manner.thoughtful"),
    ),
    dict(
        id="curious",
        name="Lively and curious",
        description=prompt_text("cast", "manner.curious"),
    ),
    dict(
        id="ironic",
        name="Ironic and direct",
        description=prompt_text("cast", "manner.ironic"),
    ),
    dict(
        id="warm",
        name="Warm and attentive",
        description=prompt_text("cast", "manner.warm"),
    ),
]
RELATIONSHIPS = [
    dict(
        id="longtime_colleagues",
        name="Longtime colleagues",
        description=prompt_text("cast", "relationship.longtime_colleagues"),
    ),
    dict(
        id="friends",
        name="Old friends",
        description=prompt_text("cast", "relationship.friends"),
    ),
    dict(
        id="colleagues",
        name="Colleagues",
        description=prompt_text("cast", "relationship.colleagues"),
    ),
    dict(
        id="guest",
        name="Host and guest",
        description=prompt_text("cast", "relationship.guest"),
    ),
]
VERSION = "casting-suggestions/3"
