"""Transport contracts shared by preview and episode actions."""

from typing import Annotated

from fastapi import Header

QuoteHash = Annotated[
    str | None,
    Header(
        alias="X-Podgen-Quote",
        pattern="^[0-9a-f]{64}$",
        description="Hosted paid actions require the hash from the matching quote.",
    ),
]

_WAV = {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}
AUDIO = {
    200: {"content": _WAV, "description": "The authorized revision, with ETag and Accept-Ranges"},
    206: {"content": _WAV, "description": "Requested byte range"},
    416: {"description": "Unsatisfiable byte range"},
}
