"""Field contents only; the system instructions own editorial principles and ending choices."""

from podgen.writing.prompts.text import text as prompt_text

READER_FIELDS = {
    "findings": prompt_text("editorial-input", "reader.findings"),
    "revision_scope": prompt_text("editorial-input", "revision_scope"),
    "strengths": prompt_text("editorial-input", "strengths"),
    "recommendation": prompt_text("editorial-input", "recommendation"),
}
READER_FINDING_FIELDS = {
    "observation": prompt_text("editorial-input", "observation"),
    "requested_change": prompt_text("editorial-input", "requested_change"),
    "preserve": prompt_text("editorial-input", "preserve"),
}


def describe_reader(schema):
    for field, description in READER_FIELDS.items():
        schema["properties"][field]["description"] = description
    for field, description in READER_FINDING_FIELDS.items():
        schema["$defs"]["EditorialFinding"]["properties"][field]["description"] = description
