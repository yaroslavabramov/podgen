"""Full production workflow double, including independent report/source reads."""

import json
from copy import deepcopy

from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.models.contracts import WireReply
from tests.author_responses import author_response
from tests.own_plan_provider import proposal
from tests.reading_audit_cases import report
from tests.support.independent_readings import ReadingProvider


class ResearchProvider:
    require_first_fact_edit = True
    require_local_plan_edit = False

    def __init__(self):
        self.requests = []
        self.writer = ReadingProvider()

    def submit(self, body, *, client_request_id):
        self.requests.append(deepcopy(body))
        stage = body["metadata"]["podgen_stage"]
        if stage.startswith("revise-"):
            return self.writer.submit(body, client_request_id=client_request_id)
        data = request_payload(
            dict(body, input=[next(item for item in body["input"] if item.get("role") == "user")])
        )
        turn = int(body["metadata"].get("podgen_source_turn", 0))
        reads = bool(body.get("tools")) and (stage.startswith("plan") or stage == "fact-review")
        if (
            stage == "fact-review-1"
            and turn == 0
            and any("read_source" in row for row in data["audit_context"]["previous_evidence"])
        ):
            action = next(
                row["read_source"]
                for row in data["audit_context"]["previous_evidence"]
                if "read_source" in row
            )
            output = [
                dict(
                    type="function_call",
                    name=action["tool"],
                    call_id="reopen",
                    arguments=json.dumps(dict(ref=action["ref"])),
                    status="completed",
                )
            ]
        elif reads and turn == 0:
            output = [
                dict(
                    type="function_call",
                    call_id=f"{stage}_report",
                    name="read_material",
                    arguments=json.dumps(dict(ref="M1", context=True)),
                    status="completed",
                ),
                dict(
                    type="function_call",
                    call_id=f"{stage}_source",
                    name="read_source",
                    arguments=json.dumps(dict(ref="S11")),
                    status="completed",
                ),
            ]
        else:
            if stage in ("plan", "plan-revise"):
                value = proposal(
                    dict(
                        material_catalog=["M1"],
                        speaker_labels=[s["label"] for s in data["assignment"]["speakers"]],
                    ),
                    stage,
                )
                value["plan"]["ending"] = dict(
                    last_moment="The investigation reaches its result.",
                    why_end_here="The promised account reaches its answer.",
                    promises_to_close=[],
                )
            elif stage == "plan-polish":
                (field,) = data["authorized_fields"]
                value = dict(
                    complete=True,
                    fields=[dict(field=field, value="A request was filed.")],
                    reason="Remove the unsupported outcome.",
                )
            elif stage.startswith("plan-qualifications"):
                value = {"findings": []}
            elif stage.startswith("plan-review"):
                revise = stage == "plan-review"
                value = dict(
                    decision="revise" if revise else "accept",
                    decision_reason="Separate inspection of report and retained document.",
                    listener_answer="The account has a supported route.",
                    strengths=[],
                    findings=[
                        dict(
                            targets=["/plan/route_summary"],
                            priority="important",
                            observation="Clarify the route.",
                            requested_change="Connect the observations.",
                            preserve=[],
                            material_refs=["M1"],
                        )
                    ]
                    if revise
                    else [],
                    research_requests=[],
                    duration_note="No timed reading.",
                )
                if "revision_check" in data:
                    if self.require_local_plan_edit and stage == "plan-review-revised":
                        value["decision"] = "revise"
                        value["findings"].append(
                            dict(
                                targets=["/plan/working_answer"],
                                priority="important",
                                origin="introduced_or_regression",
                                observation="Only the request is documented.",
                                requested_change="Remove the unsupported outcome.",
                                preserve=[],
                                material_refs=["M1"],
                            )
                        )
                    value["assignment_results"] = [
                        dict(
                            assignment_id=id_,
                            outcome="achieved",
                            judgment="The revision resolves it.",
                            followup_finding=None,
                        )
                        for id_ in data["revision_check"]["your_assignment_ids"]
                    ]
            elif stage == "draft":
                assert data["support"][0]["card_id"] == "M1"
                value = dict(
                    utterances=[
                        dict(
                            speaker=data["assignment"]["speakers"][0]["label"],
                            text="The investigation followed the water. The conclusion concerns this investigation.",
                        )
                    ]
                )
            else:
                fact = stage.startswith("fact-review")
                context = data["audit_context"]
                script = dict(
                    utterances=[
                        {k: v for k, v in row.items() if k != "index"} for row in data["script"]["utterances"]
                    ]
                )
                value = report(
                    script,
                    fact=fact,
                    context=context,
                    required=self.require_first_fact_edit and fact and stage == "fact-review",
                    source_id="E2" if context["phase"] == "first" else "H1",
                    source_review="current" if context["phase"] == "first" else "previous",
                )
                if fact and value["recommendation"] == "keep":
                    # This fixture checks one scoped statement, with no causal,
                    # chronological or population-wide claims to leave unfinished.
                    for area in value["audit"]["areas"]:
                        if area["status"] == "unchecked":
                            area.update(
                                status="not_applicable",
                                explanation="No such claim is asserted by this synthetic scoped account.",
                            )
                if fact and value["findings"]:
                    value["findings"][0]["support_labels"] = ["M1"]
            from jsonschema import Draft202012Validator

            serialized = author_response(body, value)
            Draft202012Validator(body["text"]["format"]["schema"]).validate(json.loads(serialized))
            output = [
                dict(
                    type="message",
                    role="assistant",
                    content=[dict(type="output_text", text=serialized)],
                )
            ]
        return WireReply(
            json.dumps(
                dict(
                    id="resp_" + str(len(self.requests)),
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=output,
                    usage=dict(input_tokens=100, output_tokens=100),
                ),
                ensure_ascii=False,
            ).encode()
        )
