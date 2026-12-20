"""Strict function definitions pinned alongside the revision response forms."""

from podgen.writing.prompts.text import text as prompt_text

from .session import FINISH, SESSION_TOOLS


def _object(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def definitions(speakers):
    index = dict(type="integer", minimum=0)
    position = dict(anyOf=[index, dict(type="null")])
    text = dict(type="string", minLength=1)
    quote = dict(anyOf=[text, dict(type="null")])
    row = _object(speaker=dict(type="string", enum=list(speakers)), text=text)
    forms = {
        "replace_text": _object(index=index, quote=quote, replacement=text),
        "delete_text": _object(index=index, quote=quote),
        "insert_text": _object(before_index=position, utterances=dict(type="array", items=row, minItems=1)),
        "move_text": _object(first_index=index, last_index=index, before_index=position),
        FINISH: _object(version=index),
        "read_script": _object(first_index=position, last_index=position),
    }
    assert forms.keys() == SESSION_TOOLS
    return [
        dict(
            type="function",
            name=name,
            description=prompt_text("revision", name),
            parameters=schema,
            strict=True,
        )
        for name, schema in forms.items()
    ]
