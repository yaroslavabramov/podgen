"""Build a saved-plan copyedit request without submitting it to a provider."""

import argparse
import json
from pathlib import Path

INSTRUCTIONS = Path(__file__).with_name("copyedit-plan-qualifications.md")


def copyedit_request(candidate, language, model):
    if not isinstance(candidate.get("plan"), dict):
        raise ValueError("Copyediting requires a plan")
    payload = {"output_language": language, "plan": candidate["plan"]}
    if "editorial_notes" in candidate:
        choice = candidate["story_selection"]
        payload["selected_story"] = choice[choice["selected"]]
        payload["internal_notes"] = [
            {"scene": note["scene"], "note": note["note"]} for note in candidate["editorial_notes"]
        ]
    fields = ("path", "before", "after")
    edit = {
        "type": "object",
        "additionalProperties": False,
        "required": list(fields),
        "properties": {name: {"type": "string"} for name in fields},
    }
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["edits"],
        "properties": {"edits": {"type": "array", "items": edit}},
    }
    return {
        "model": model,
        "instructions": INSTRUCTIONS.read_text(),
        "input": [
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}
        ],
        "text": {
            "format": {"type": "json_schema", "name": "plan_copyedit", "schema": schema, "strict": True}
        },
        "reasoning": {"effort": "medium"},
        "max_output_tokens": 6400,
        "store": False,
        "service_tier": "default",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("request", type=Path)
    parser.add_argument("--language", required=True)
    parser.add_argument("--model", default="gpt-6.1-sol")
    args = parser.parse_args()
    source = json.loads(args.candidate.read_text())
    request = copyedit_request(source.get("output", source), args.language, args.model)
    with args.request.open("x") as stream:
        json.dump(request, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
