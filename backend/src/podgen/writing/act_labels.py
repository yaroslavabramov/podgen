"""Act labels cross from a plan to a spoken turn as single bracketed lines."""

import re
from typing import Annotated

from pydantic import AfterValidator

from podgen.domain.role_output import FullText

END, SILENT = "[END]", "[SILENT]"
MARKER = re.compile(r"\[([^\[\]]+)\]")


def _act_label(value: str) -> str:
    marker = f"[{value}]"
    if marker in (END, SILENT) or marker.splitlines() != [marker] or not MARKER.fullmatch(marker):
        raise ValueError("invalid_act_label")
    return value


ActLabel = Annotated[FullText, AfterValidator(_act_label)]
