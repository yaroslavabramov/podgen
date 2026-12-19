"""Plan acceptance records: clearance, review decisions, supplemental research selections and continuations of planning."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import Contract, RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import query
from podgen.persistence.read_authorization import read_connection
from podgen.persistence.repository import timestamp
from podgen.research.materials.contracts import same_story_input as same_story_input
from podgen.runtime.editorial.contracts import RunFailure, WritingRunCommand, command_payload
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.turns import lineage
from podgen.runtime.editorial.workflow import stages_for
from podgen.runtime.requests.compiler import materials_hash
from podgen.writing import plan_editing, story_planning
from podgen.writing.editorial_contract import EditorialPlan
from podgen.writing.plan_editing import BLIND, CANDIDATES, DIRECT, JUDGMENT, ORDINARY, POLISH
from podgen.writing.plan_editing import VERSION as PLAN_EDITING_VERSION
from podgen.writing.plan_editing.readings import combine, direct
from podgen.writing.planning_roles import PlanReviewOutput
from podgen.writing.planning_versions import planning_snapshot


def has_blocking_requests(output):
    return any(item["blocking"] for item in output.get("research_requests", []))


def clearance_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, "planning-clearance"))


def record(journal, command, records, candidate, candidate_ref, review, review_ref):
    if has_blocking_requests(review) or review["decision"] == "needs_research":
        raise RunFailure("planning_needs_research", run_id=command.run_id)
    if review["decision"] != "accept":
        raise RunFailure("planning_revision_limit_exhausted", run_id=command.run_id)
    proof = dict(
        contract="writing-planning-clearance-v1",
        run_id=str(command.run_id),
        candidate_plan_ref=candidate_ref,
        candidate_plan_hash=digest(candidate),
        plan_review_ref=review_ref,
        executed_stages=list(records),
        decision="accept",
        semantic_acceptance=False,
        production_ready=False,
    )
    if command.plan_editorial_policy:
        proof["plan_editorial_policy"] = command.plan_editorial_policy
    journal.record(proof, record_id=clearance_ref(command.run_id).record_id)
    return proof


def verify_clearance(journal, run_id):
    return clearance_records(journal, run_id)[0]


def clearance_records(journal, run_id):
    proof = journal.read(clearance_ref(run_id))
    candidate, review = journal.read_many(
        [
            RuntimeRef.model_validate(proof["candidate_plan_ref"]),
            RuntimeRef.model_validate(proof["plan_review_ref"]),
        ]
    )
    if policy := proof.get("plan_editorial_policy"):
        from podgen.writing.plan_editing import VERSIONS

        if policy not in VERSIONS or review["contract"] != policy:
            raise ContractError("invalid_planning_clearance")
        verify_approval(journal, review, proof["plan_review_ref"])

    if (
        proof["run_id"] != str(run_id)
        or proof["decision"] != "accept"
        or candidate["run_id"] != str(run_id)
        or review["run_id"] != str(run_id)
        or review["candidate_plan_ref"] != proof["candidate_plan_ref"]
        or review["candidate_plan_hash"] != proof["candidate_plan_hash"]
        or digest(candidate["output"]) != proof["candidate_plan_hash"]
        or review["output"]["decision"] != "accept"
        or has_blocking_requests(candidate["output"])
        or has_blocking_requests(review["output"])
    ):
        raise ContractError("invalid_planning_clearance")
    return proof, candidate, review


def decision_ref(ordinary_ref):
    return RuntimeRef(
        record_kind="tool_execution",
        record_id=uuid5(UUID(str(ordinary_ref["record_id"])), PLAN_EDITING_VERSION),
    )


def latest_candidate(journal, run_id, stages):
    names = [s for s in CANDIDATES if s in stages]
    attempts = journal.attempts_many(run_id, names)
    for stage in reversed(names):
        if rows := attempts[stage]:
            row = rows[-1]
            if row["status"] == "completed":
                record = journal.output(row)
                if stage != POLISH or record["output"].get("complete") is not False:
                    return row, record
    return None, None


def effective(journal, ordinary, ref):
    combined_ref = decision_ref(ref.model_dump(mode="json"))
    combined = journal.read(combined_ref)
    if (
        combined["ordinary_ref"] != ref.model_dump(mode="json")
        or combined["ordinary"] != ordinary["output"]
        or combined["candidate_plan_ref"] != ordinary["candidate_plan_ref"]
        or combined["candidate_plan_hash"] != ordinary["candidate_plan_hash"]
    ):
        raise ContractError("plan_editorial_decision_binding_mismatch")
    return combined_ref, combined


def verify_approval(journal, decision, ref):
    refs = [decision[k] for k in ("ordinary_ref", "independent_ref", "judgment_ref") if decision[k]]
    if not decision["independent_ref"] or ref != decision_ref(decision["ordinary_ref"]).model_dump(
        mode="json"
    ):
        raise ContractError("plan_editorial_approval_missing")
    records = journal.read_many([RuntimeRef.model_validate(r) for r in refs])
    if any(
        any(record[key] != decision[key] for key in ("run_id", "candidate_plan_hash", "candidate_plan_ref"))
        for record in records
    ):
        raise ContractError("plan_editorial_approval_candidate_mismatch")
    ordinary, blind, *judgments = records
    index = ORDINARY.index(decision["stage"])
    previous_ref = decision["previous_review_ref"]
    if (
        ordinary["stage"] != ORDINARY[index]
        or blind["stage"] != BLIND[index]
        or (ordinary["review_dependencies"]["previous_review"] != previous_ref)
    ):
        raise ContractError("plan_editorial_reading_binding_mismatch")
    if decision["contract"] == DIRECT:
        if judgments or decision["judgment_ref"]:
            raise ContractError("plan_editorial_direct_policy_has_no_judgment")
        qualified = direct(blind["output"], final=index == len(ORDINARY) - 1)
    elif judgments:
        (judgment,) = judgments
        if judgment["stage"] != JUDGMENT[index] or judgment["review_dependencies"] != {
            "independent_reading": decision["independent_ref"],
            "previous_review": decision["previous_review_ref"],
        }:
            raise ContractError("plan_editorial_judgment_binding_mismatch")
        qualified = judgment["output"]
    elif blind["output"]["findings"]:
        raise ContractError("plan_editorial_judgment_missing")
    else:
        if previous_ref:
            previous = journal.read(RuntimeRef.model_validate(previous_ref))
            if any(row["reading"] == "qualifications" for row in previous["assignments"]):
                raise ContractError("plan_editorial_assignment_verification_missing")
        qualified = {"decision": "accept", "findings": []}
    output, tasks = combine(ordinary["output"], qualified)
    if (
        output != decision["output"]
        or tasks != decision["assignments"]
        or ordinary["output"] != decision["ordinary"]
        or qualified != decision["qualifications"]
    ):
        raise ContractError("plan_editorial_approval_changed")


VERSION = "accepted-plan-research-selection/1"


def selection_ref(run_id):
    return RuntimeRef(record_kind="tool_execution", record_id=uuid5(run_id, VERSION))


def _stored(journal, *refs):
    # Both records have fixed generic identities. No private alias lookup or
    # separate existence query is required before authorizing the pair.
    with read_connection(journal.repo) as tx:
        journal.authorize(tx)
    return journal.repo.get_existing_runtimes(journal.project, refs)


def load(journal, run_id):

    with journal.read_operation():
        ref, selection = clearance_ref(run_id), selection_ref(run_id)
        records = _stored(journal, ref, selection)
        if ref not in records:
            return {}
        clearance, saved = records[ref], records.get(selection)
    if saved is None:
        # Existing clearances are immutable. Adopt their exact selection in a
        # separate versioned record without changing archived model requests.
        saved = capture(journal, run_id, clearance)
    if (
        saved.get("contract") != VERSION
        or saved.get("run_id") != str(run_id)
        or saved.get("clearance_ref") != clearance_ref(run_id).model_dump(mode="json")
        or saved.get("clearance_hash") != digest(clearance)
        or saved.get("candidate_plan_ref") != clearance["candidate_plan_ref"]
        or saved.get("plan_review_ref") != clearance["plan_review_ref"]
        or clearance.get("run_id") != str(run_id)
        or clearance.get("decision") != "accept"
    ):
        raise ContractError("research_annex_plan_binding_changed")
    return saved["selections_by_plan"]


def capture(journal, run_id, clearance):
    with journal.read_operation():
        saved, created = _capture(journal, run_id, clearance)
    if created:
        journal.record(saved, record_id=selection_ref(run_id).record_id)
    return saved


def _capture(journal, run_id, clearance):

    ref = selection_ref(run_id)
    existing = _stored(journal, ref).get(ref)
    if existing is not None:
        if existing["clearance_hash"] != digest(clearance):
            raise ContractError("research_annex_plan_binding_changed")
        return existing, False
    if verify_clearance(journal, run_id) != clearance:
        raise ContractError("research_annex_plan_binding_changed")
    rows = []
    stages = ("plan", "plan-revise", "plan-review", "plan-review-revised")
    if "plan-review-polished" in clearance.get("executed_stages", ()):
        stages += ("plan-polish", "plan-review-polished")
    attempts = journal.attempts_many(run_id, stages)
    for stage, attempts_for_stage in attempts.items():
        if attempts_for_stage and (row := attempts_for_stage[-1])["status"] == "completed":
            rows.append((stage, row, journal.output(row)))
    accepted = {clearance["candidate_plan_ref"]["record_id"]: clearance["candidate_plan_hash"]}
    selections, evidence = {}, []
    for stage, row, record in rows:
        if stage.startswith("plan-review"):
            if (
                record["candidate_plan_ref"] != clearance["candidate_plan_ref"]
                or record["output"].get("decision") != "accept"
            ):
                continue
            plan_hash = record["candidate_plan_hash"]
        else:
            if str(row["output_record_id"]) not in accepted:
                continue
            plan_hash = digest(record["output"])
            if accepted[str(row["output_record_id"])] != plan_hash:
                raise ContractError("research_annex_plan_binding_changed")
        selected = selections.setdefault(plan_hash, [])
        references = [
            item.reference
            for item in journal.event_metadata(lineage(journal, row))
            if item.kind == "source_tool_result" and item.data.get("name") == "select_research_result"
        ]
        for offset in range(0, len(references), 64):
            batch = references[offset : offset + 64]
            for ref, receipt in zip(batch, journal.read_many(batch), strict=True):
                data = receipt["data"]
                if data["name"] == "select_research_result" and data["result"].get("selected"):
                    selected.append(
                        dict(result_id=data["arguments"]["result_id"], reason=data["arguments"]["reason"])
                    )
                    evidence.append(dict(event_id=str(ref.record_id), sha256=digest(receipt)))
    saved = dict(
        contract=VERSION,
        run_id=str(run_id),
        clearance_ref=clearance_ref(run_id).model_dump(mode="json"),
        clearance_hash=digest(clearance),
        candidate_plan_ref=clearance["candidate_plan_ref"],
        plan_review_ref=clearance["plan_review_ref"],
        selections_by_plan=selections,
        selection_event_receipts=evidence,
    )
    return saved, True


KEY = "planning_continuation"
CONTRACT = "planning-continuation/1"


def last_pair(journal, run_id):
    """Find the latest completed candidate and a completed review of that exact version."""
    manifest = journal.manifest(run_id)
    stages = manifest["stages"]

    selected, candidate = latest_candidate(journal, run_id, stages)
    if selected is None:
        raise ContractError("planning_continuation_candidate_missing")
    candidate_ref = RuntimeRef(record_kind="tool_execution", record_id=selected["output_record_id"])
    for stage in reversed(stages):
        if stage not in plan_editing.ORDINARY:
            continue
        row = journal.invocation(run_id, stage)
        if row and row["status"] == "completed":
            review = journal.output(row)
            if review.get("candidate_plan_ref") == candidate_ref.model_dump(mode="json"):
                if (
                    candidate.get("run_id") != str(run_id)
                    or review.get("run_id") != str(run_id)
                    or review.get("candidate_plan_hash") != digest(candidate["output"])
                ):
                    raise ContractError("planning_continuation_review_binding_mismatch")
                ref = RuntimeRef(record_kind="tool_execution", record_id=row["output_record_id"])
                if manifest["command"].get(plan_editing.KEY):
                    ref, review = effective(journal, review, ref)
                return candidate_ref, candidate, ref, review
    raise ContractError("planning_continuation_review_missing")


def _eligible(journal, parent_id):
    row = journal.run(parent_id)
    if row is None or row["failure_code"] != "planning_revision_limit_exhausted":
        raise ContractError("planning_continuation_requires_exhausted_run")
    manifest = journal.manifest(parent_id)
    command = WritingRunCommand.model_validate(manifest["command"])
    if (
        manifest.get("input_contract") != "editorial-role-packets/1"
        or command.input_contract != "editorial-role-packets/1"
        or command.plan_mode != "own-plan"
    ):
        raise ContractError("planning_continuation_requires_editorial_own_plan")
    if any(
        journal.invocation(parent_id, stage) is not None
        for stage in manifest["stages"]
        if not stage.startswith("plan")
    ):
        raise ContractError("planning_continuation_source_already_writing")
    return manifest, command


def _lineage(manifest, parent_id, limit):
    prior = manifest.get(KEY)
    if prior is None:
        if limit is None or limit < 1:
            raise ContractError("planning_continuation_limit_required")
        return parent_id, 1, limit
    if prior.get("contract") != CONTRACT:
        raise ContractError("unknown_planning_continuation_contract")
    inherited = prior["max_additional_revisions"]
    if limit is not None and limit != inherited:
        raise ContractError("planning_continuation_limit_changed")
    depth = prior["depth"] + 1
    if depth > inherited:
        raise ContractError("planning_continuation_limit_exhausted")
    return UUID(prior["root_run_id"]), depth, inherited


def continuation_id(parent_id):
    return uuid5(parent_id, CONTRACT)


def _command(source, parent_id, run_id, ceiling):
    values = source.model_dump(mode="json")
    values.update(
        run_id=str(run_id),
        planning_parent_run_id=str(parent_id),
        planning_continuation_limit=ceiling,
        max_plan_revisions=1,
    )
    return WritingRunCommand.model_validate(values)


def build_command(journal, parent_id, run_id=None, *, limit=None):
    expected_id = continuation_id(parent_id)
    if run_id is not None and run_id != expected_id:
        raise ContractError("planning_continuation_run_id_mismatch")
    run_id = expected_id
    manifest, source = _eligible(journal, parent_id)
    _, _, ceiling = _lineage(manifest, parent_id, limit)
    return _command(source, parent_id, run_id, ceiling)


def source_binding(journal, command, materials):
    parent = command.planning_parent_run_id
    if command.run_id != continuation_id(parent):
        raise ContractError("planning_continuation_run_id_mismatch")
    manifest, source = _eligible(journal, parent)
    root, depth, limit = _lineage(manifest, parent, command.planning_continuation_limit)
    expected = _command(source, parent, command.run_id, limit)
    if command != expected:
        raise ContractError("planning_continuation_command_binding_mismatch")
    if manifest["materials_hash"] != materials_hash(materials.as_payload()):
        raise ContractError("planning_continuation_material_binding_mismatch")
    candidate_ref, candidate, review_ref, review = last_pair(journal, parent)
    proposal = planning_snapshot(candidate["output"])
    assessment = PlanReviewOutput.model_validate(review["output"])
    proposal.validate_against(
        material_locators=materials.material_catalog,
        speaker_ids=story_planning.speaker_labels(
            materials.speaker_labels, story_planning.from_manifest(manifest)
        ),
    )
    assessment.validate_against(proposal, material_locators=materials.material_catalog)
    if (
        proposal.status != "ready"
        or assessment.decision != "revise"
        or any(item.blocking for item in assessment.research_requests)
    ):
        raise ContractError("planning_continuation_requires_revisable_candidate")
    binding = dict(
        contract=CONTRACT,
        parent_run_id=str(parent),
        root_run_id=str(root),
        depth=depth,
        max_additional_revisions=limit,
        parent_manifest_hash=digest(manifest),
        candidate_plan_ref=candidate_ref.model_dump(mode="json"),
        candidate_plan_hash=digest(proposal.model_dump(mode="json")),
        plan_review_ref=review_ref.model_dump(mode="json"),
        plan_review_hash=digest(assessment.model_dump(mode="json")),
        materials_hash=manifest["materials_hash"],
    )
    return binding, manifest, candidate, review


def verify(journal, command, manifest, materials):
    binding, _, candidate, review = source_binding(journal, command, materials)
    if manifest.get(KEY) != binding:
        raise ContractError("planning_continuation_binding_changed")
    return candidate, review


class ApprovedEditorialPlan(Contract):
    contract: Literal["approved-editorial-plan/1"] = "approved-editorial-plan/1"
    source_run_id: UUID
    clearance_ref: RuntimeRef
    candidate_ref: RuntimeRef
    candidate_hash: str
    # Use exactly the same supported plan variants as an admitted fixed plan.
    plan: EditorialPlan


def export_plan_ref(journal, run_id):
    manifest = journal.manifest(run_id)
    if (
        manifest.get("input_contract") != "editorial-role-packets/1"
        or manifest.get("plan_mode") != "own-plan"
    ):
        raise ContractError("accepted_plan_requires_own_plan")
    verify_clearance(journal, run_id)
    return clearance_ref(run_id)


def load_approved_plan(repo, project, shared_ref, packet, clearance):
    # Only evaluation-capable actors may reuse evaluation-only clearances.
    scoped = repo
    journal = WritingJournal(scoped, project)
    with scoped.database.read_transaction() as tx:
        journal.authorize(tx)
    record = journal.read(clearance)
    if record.get("contract") != "writing-planning-clearance-v1":
        raise ContractError("expected_planning_clearance")
    run_id = UUID(record["run_id"])
    if export_plan_ref(journal, run_id) != clearance:
        raise ContractError("accepted_plan_clearance_mismatch")
    manifest = journal.manifest(run_id)
    retold = manifest["author_ref"] != shared_ref.model_dump(mode="json")
    if retold and not same_story_input(
        scoped, project, RuntimeRef.model_validate(manifest["author_ref"]), packet
    ):
        raise ContractError("accepted_plan_shared_input_mismatch")
    material_ref = RuntimeRef.model_validate(record["candidate_plan_ref"])
    saved = journal.read(material_ref)["output"]
    plan = planning_snapshot(saved)
    from podgen.writing.card_catalog import catalog

    speakers = story_planning.speaker_labels(
        [s.label for s in packet.assignment.speakers], story_planning.from_manifest(manifest)
    )
    if retold and plan.plan:
        # The story is told by other hosts; the plan's own host functions stay as planned.
        speakers = [host.speaker_id for host in plan.plan.host_functions]
    plan.validate_against(material_locators=catalog(packet), speaker_ids=speakers)
    if digest(plan.model_dump(mode="json")) != record["candidate_plan_hash"]:
        raise ContractError("accepted_plan_hash_mismatch")
    return ApprovedEditorialPlan(
        source_run_id=run_id,
        clearance_ref=clearance,
        candidate_ref=material_ref,
        candidate_hash=record["candidate_plan_hash"],
        plan=plan,
    )


# Who tells the story is not part of it: a plan accepted on the same research may be retold in another format.


def _mark_id(run_id, event):
    return uuid5(run_id, "planning-checkpoint/1:" + event)


@dataclass
class PlanningCheckpoint:
    run_id: UUID
    paused: datetime | None = None
    resumed: datetime | None = None

    @classmethod
    def load(cls, journal, run_id):
        started, ended = _mark_id(run_id, "paused"), _mark_id(run_id, "resumed")
        with journal.repo.database.read_transaction() as tx:
            journal.authorize(tx)
            rows = (
                query(
                    tx,
                    """SELECT record_id, payload FROM runtime_records
                   WHERE project_id=:p AND record_id IN (:started,:ended) AND record_kind='tool_execution'""",
                    p=journal.project,
                    started=started,
                    ended=ended,
                )
                .mappings()
                .all()
            )
        times = {}
        for row in rows:
            event = "paused" if row["record_id"] == started else "resumed"
            payload = row["payload"]
            if (
                payload.get("contract") != "planning-checkpoint/1"
                or payload.get("run_id") != str(run_id)
                or payload.get("event") != event
                or payload.get("clearance_ref") != clearance_ref(run_id).model_dump(mode="json")
            ):
                raise Conflict("invalid_planning_checkpoint")
            times[event] = datetime.fromisoformat(payload["at"])
        if "resumed" in times and ("paused" not in times or times["resumed"] < times["paused"]):
            raise Conflict("invalid_planning_checkpoint")
        return cls(run_id, **times)

    def wait_time(self, now):
        return (self.resumed or now) - self.paused if self.paused else timedelta(0)

    def mark(self, journal, event, now):
        if event == "paused" and self.paused is not None:
            return
        if event == "resumed" and (self.paused is None or self.resumed is not None):
            return
        journal.record(
            dict(
                contract="planning-checkpoint/1",
                run_id=str(self.run_id),
                event=event,
                at=now.isoformat(),
                clearance_ref=clearance_ref(self.run_id).model_dump(mode="json"),
            ),
            record_id=_mark_id(self.run_id, event),
        )
        setattr(self, event, now)


def result(command, plan, totals):
    return dict(
        run_id=str(command.run_id),
        case_id=command.case_id,
        status="plan_ready",
        accepted_plan_ref=plan["accepted_plan_ref"],
        accepted_plan_hash=plan["accepted_plan_hash"],
        plan_review_ref=plan["plan_review_ref"],
        planning_clearance_ref=plan["planning_clearance_ref"],
        token_usage_or_reservation=totals,
        semantic_acceptance=False,
        production_ready=False,
    )


def restore(journal, run_id, materials, manifest=None):
    if not hasattr(materials, "runtime_annex"):
        return
    with journal.read_operation():
        _restore(journal, run_id, materials, manifest)


def _restore(journal, run_id, materials, current_manifest):
    materials.runtime_annex.clear()
    if journal.run(run_id) is None:
        return
    inherited = getattr(getattr(materials, "fixed", None), "source_run_id", None)
    pending, seen = [run_id] + ([inherited] if inherited else []), set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        manifest = (
            current_manifest
            if current == run_id and current_manifest is not None
            else journal.manifest(current)
        )
        for key in ("planning_continuation", "editorial_continuation"):
            if manifest.get(key):
                from uuid import UUID

                pending.append(UUID(manifest[key]["parent_run_id"]))
        for plan_hash, selections in load(journal, current).items():
            materials.runtime_annex.setdefault(plan_hash, []).extend(selections)


def assemble(command, parent, binding):
    manifest = deepcopy(parent)
    stages = stages_for(command)
    manifest.update(
        command=command_payload(command),
        stages=list(stages),
        created_at=timestamp(),
        **{KEY: binding},
    )
    for field in ("prompt_refs", "role_instructions_versions", "response_schemas"):
        manifest[field] = {stage: manifest[field][stage] for stage in stages}
    if "writer_response_contract" in manifest:
        from podgen.writing.author_reply import contract_pin, verify_pin

        labels = parent["writer_response_contract"]["speakers"]
        verify_pin(parent, labels)
        manifest["writer_response_contract"] = contract_pin(manifest, labels)
    return manifest


def create(command, journal, materials):
    binding, parent, _, _ = source_binding(journal, command, materials)
    return journal.create_run(command, assemble(command, parent, binding))
