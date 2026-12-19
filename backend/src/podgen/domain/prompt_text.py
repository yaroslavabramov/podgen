"""Read named blocks of short model-facing wording from a package's Markdown file.

A text file is a list of named blocks:

    {{section Model.field}}
    Exact wording, possibly over several lines.
    {{endsection}}

The newline after the opening marker and before the closing marker belongs to the file layout,
not to the text.
"""

import re
from importlib.resources import files

from podgen.domain.errors import ContractError

BLOCK = re.compile(r"\{\{section ([A-Za-z0-9_.:-]+)\}\}\n(.*?)\n\{\{endsection\}\}", re.DOTALL)


def sections(package, path):
    raw = files(package).joinpath(*path.split("/")).read_bytes().decode("utf-8")
    found = BLOCK.findall(raw)
    result = dict(found)
    if len(result) != len(found):
        raise ContractError("duplicate_prompt_text_section")
    return result
