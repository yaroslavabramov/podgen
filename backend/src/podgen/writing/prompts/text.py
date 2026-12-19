"""Short model-facing wording of the writing stages: schema descriptions, tool texts and messages.

Python owns structure and selects a block of `current/text/<name>.md` by name.
"""

from podgen.domain.errors import ContractError
from podgen.domain.prompt_text import sections


def text(name, key):
    try:
        return sections("podgen.writing.prompts", f"current/text/{name}.md")[key]
    except KeyError:
        raise ContractError("unknown_prompt_text_section") from None
