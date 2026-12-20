"""Replace the author's reply inside a provider envelope."""

import json

from jsonschema import Draft202012Validator

from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response


def rewrite_reply(body, envelope, value):
    serialized = author_response(body, value)
    Draft202012Validator(body["text"]["format"]["schema"]).validate(json.loads(serialized))
    envelope["output"][0]["content"][0]["text"] = serialized
    return WireReply(json.dumps(envelope).encode())
