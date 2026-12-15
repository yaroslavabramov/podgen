"""Versioned manner/relationship suggestions, never turn-frequency instructions."""

MANNERS = [
    dict(
        id="thoughtful",
        name="Calm and thoughtful",
        description="Explores what is happening carefully, reacts with restraint, and chooses precise words.",
    ),
    dict(
        id="curious",
        name="Lively and curious",
        description="Gets absorbed in details, expresses surprise openly, and enjoys developing the other host’s ideas.",
    ),
    dict(
        id="ironic",
        name="Ironic and direct",
        description="Notices absurdities, speaks directly, and has a dry sense of humor.",
    ),
    dict(
        id="warm",
        name="Warm and attentive",
        description="Pays attention to people, their decisions and feelings; speaks with warmth and interest.",
    ),
]
RELATIONSHIPS = [
    dict(
        id="friends",
        name="Old friends",
        description="The hosts have known each other for years, talk comfortably, and can tease each other.",
    ),
    dict(
        id="colleagues",
        name="Colleagues",
        description="The hosts respect each other and feel comfortable asking for clarification or disagreeing.",
    ),
    dict(
        id="guest",
        name="Host and guest",
        description="The hosts get to know each other through the conversation and do not assume they know everything about each other.",
    ),
]
VERSION = "casting-suggestions/2"
