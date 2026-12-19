"""Compile a single selection request from the rejected reading and its pinned instructions."""

from copy import deepcopy

from podgen.domain.errors import ContractError
from podgen.runtime.models.reader_transport import temporary_background
from podgen.writing.anchor_selection import AnchorChoices
from podgen.writing.reading_audit.link_repair import LinkChoices, LinkRepairPlan

from .attempts import attempt_identity
from .repair_projection import anchor_payload, replace_input


def compile_selection(original, request, plan, manifest):
    links = isinstance(plan, LinkRepairPlan)
    kind = "link_repair" if links else "anchor_repair"
    pinned = manifest.get(kind + "_instructions")
    if (
        not isinstance(pinned, dict)
        or set(pinned) != {"version", "body"}
        or not isinstance(pinned["version"], str)
        or not isinstance(pinned["body"], str)
        or not pinned["body"].strip()
    ):
        raise ContractError("invalid_pinned_" + kind + "_instructions")
    body = deepcopy(request)
    index = original["attempt_index"] + 1
    invocation_id = attempt_identity(original["run_id"], original["stage"], index, kind, original)
    body["metadata"].update(
        podgen_invocation_id=str(invocation_id),
        podgen_attempt_index=str(index),
        podgen_parent_invocation_id=str(original["invocation_id"]),
    )
    body["text"]["format"] = dict(
        type="json_schema",
        name="reader_links" if links else "anchor_choices",
        schema=(LinkChoices if links else AnchorChoices).model_json_schema(),
        strict=True,
    )
    # A repair is a small standalone selection, even for a background reading.
    if temporary_background(body):
        body["background"] = False
    replace_input(body, pinned["body"], plan.as_payload() if links else anchor_payload(plan))
    return body
