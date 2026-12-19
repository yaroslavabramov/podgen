"""Public context and script format for the on-air opening exchange."""

import json

from podgen.writing.prompts.text import text as prompt_text

from .roles import WriteOutput

OPENING_ROLE = "record-opening"


def opening_messages(hosts, story_view):
    storyteller = dict(speaker=hosts.host("teller").speaker_id, subject=story_view["assignment"]["title"])
    brief = dict(
        output_language=story_view["output_language"],
        storyteller_card=storyteller,
        hosts=[dict(speaker=h.speaker_id, name=h.display_name) for h in hosts.hosts],
    )
    if hosts.show_title:
        brief["show_title"] = hosts.show_title
    return [dict(role="user", content=[dict(type="input_text", text=json.dumps(brief, ensure_ascii=False))])]


def opening_format(hosts):
    schema = WriteOutput.model_json_schema()
    schema["description"] = prompt_text("recording", "schema")
    schema["$defs"]["WriteUtterance"]["properties"]["speaker"]["enum"] = [h.speaker_id for h in hosts.hosts]
    return dict(type="json_schema", name="podcast_opening", schema=schema, strict=True)
