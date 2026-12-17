"""Immutable supplemental selections owned by one accepted planning clearance.

The journal is examined once at acceptance (or first use of a legacy clearance).
Later readers authorize the saved selection and its exact clearance, not the whole
planning conversation. Empty selections are explicit results too.
"""

from uuid import uuid5

from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.read_authorization import read_connection

from .source_tool_recovery import lineage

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
    from .plan_clearance import clearance_ref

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
    from .plan_clearance import clearance_ref, verify_clearance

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
