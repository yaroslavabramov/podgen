"""Transport contracts shared by preview and episode actions."""

from typing import Annotated

from fastapi import Header, Response

QuoteHash = Annotated[
    str | None,
    Header(
        alias="X-Podgen-Quote",
        pattern="^[0-9a-f]{64}$",
        description="Hosted paid actions require the hash from the matching quote.",
    ),
]

_AUDIO_HEADERS = {
    "Accept-Ranges": {"schema": {"type": "string", "const": "bytes"}},
    "ETag": {"description": "Quoted SHA-256 of the recording", "schema": {"type": "string"}},
    "Content-Length": {"schema": {"type": "integer"}},
}
_CONTENT_RANGE = {"Content-Range": {"schema": {"type": "string"}}}
_BINARY = {"schema": {"type": "string", "format": "binary"}}
_RANGES = [
    {
        "in": "header",
        "name": "Range",
        "description": "Up to 16 byte ranges. Overlapping ranges are merged.",
        "schema": {"type": "string"},
        "example": "bytes=0-65535",
    },
    {
        "in": "header",
        "name": "If-Range",
        "description": "A different ETag requests the whole recording.",
        "schema": {"type": "string"},
    },
]


def audio_response(*, head=False):
    """The same conditional byte transport serves voices, previews and episode masters."""
    responses = {
        200: {"description": "Authorized recording", "headers": _AUDIO_HEADERS},
        206: {
            "description": "One range with Content-Range or a multipart response",
            "headers": {**_AUDIO_HEADERS, **_CONTENT_RANGE},
        },
        416: {"description": "Unsatisfiable byte range", "headers": _CONTENT_RANGE},
    }
    if not head:
        responses[200]["content"] = {"audio/wav": _BINARY}
        responses[206]["content"] = {"audio/wav": _BINARY, "multipart/byteranges": _BINARY}
    return dict(response_class=Response, responses=responses, openapi_extra={"parameters": _RANGES})
