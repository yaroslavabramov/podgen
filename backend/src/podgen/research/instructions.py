"""Research agents' instructions and short wording, kept in `research/prompts/`."""

from importlib.resources import files

from podgen.domain.errors import ContractError
from podgen.domain.prompt_text import sections


def read(name):
    """A complete instruction file of `research/prompts/`."""
    return files("podgen.research").joinpath("prompts", name).read_bytes().decode("utf-8")


def text(name, key):
    """A block of `research/prompts/text/<name>.md`."""
    try:
        return sections("podgen.research", f"prompts/text/{name}.md")[key]
    except KeyError:
        raise ContractError("unknown_prompt_text_section") from None
