"""Field contents for complete contextual audits; editorial policies live in role instructions."""

from podgen.writing.compact_editorial_descriptions import describe_reader as describe_reader_fields
from podgen.writing.prompts.text import text as prompt_text

COMMON = {
    "coverage": prompt_text("reading-audit", "coverage"),
    "areas": prompt_text("reading-audit", "areas"),
    "overall_judgment": prompt_text("reading-audit", "overall_judgment"),
}
DECISION = {
    "decision_id": prompt_text("reading-audit", "decision_id"),
    "anchors": prompt_text("reading-audit", "anchors"),
    "contextual_meaning": prompt_text("reading-audit", "contextual_meaning"),
    "context_scope": prompt_text("reading-audit", "context_scope"),
    "rationale": prompt_text("reading-audit", "rationale"),
    "memory_summary": prompt_text("reading-audit", "memory_summary"),
}
RELATIONS = {
    "finding_links": prompt_text("reading-audit", "finding_links"),
    "assignment_results": prompt_text("reading-audit", "assignment_results"),
    "previous_dispositions": prompt_text("reading-audit", "previous_dispositions"),
    "late_findings": prompt_text("reading-audit", "late_findings"),
    "effect_on_episode": prompt_text("reading-audit", "effect_on_episode"),
}
DEFINITIONS = {
    "CoverageRange": {
        "first_utterance_index": prompt_text("reading-audit", "CoverageRange.first_utterance_index"),
        "last_utterance_index": prompt_text("reading-audit", "CoverageRange.last_utterance_index"),
        "status": prompt_text("reading-audit", "CoverageRange.status"),
        "decision_ids": prompt_text("reading-audit", "CoverageRange.decision_ids"),
        "explanation": prompt_text("reading-audit", "CoverageRange.explanation"),
    },
    "DecisionDisposition": {
        "previous_decision_id": prompt_text("reading-audit", "DecisionDisposition.previous_decision_id"),
        "disposition": prompt_text("reading-audit", "DecisionDisposition.disposition"),
        "current_decision_ids": prompt_text("reading-audit", "DecisionDisposition.current_decision_ids"),
        "context_assessment": prompt_text("reading-audit", "DecisionDisposition.context_assessment"),
        "reason": prompt_text("reading-audit", "DecisionDisposition.reason"),
    },
    "LateFinding": {
        "finding_index": prompt_text("reading-audit", "LateFinding.finding_index"),
        "reason_kind": prompt_text("reading-audit", "LateFinding.reason_kind"),
        "previous_decision_ids": prompt_text("reading-audit", "LateFinding.previous_decision_ids"),
        "previous_coverage_indices": prompt_text("reading-audit", "LateFinding.previous_coverage_indices"),
        "assignment_ids": prompt_text("reading-audit", "LateFinding.assignment_ids"),
        "current_decision_ids": prompt_text("reading-audit", "LateFinding.current_decision_ids"),
        "grounds": prompt_text("reading-audit", "LateFinding.grounds"),
        "substantive_consequence": prompt_text("reading-audit", "LateFinding.substantive_consequence"),
    },
    "FindingLink": {
        "finding_index": prompt_text("reading-audit", "FindingLink.finding_index"),
        "decision_ids": prompt_text("reading-audit", "FindingLink.decision_ids"),
    },
    "EvidenceRef": {
        "from_review": prompt_text("reading-audit", "EvidenceRef.from_review"),
        "evidence_id": prompt_text("reading-audit", "EvidenceRef.evidence_id"),
    },
}


def _fields(schema, descriptions):
    for field, description in descriptions.items():
        if field in schema.get("properties", {}):
            schema["properties"][field]["description"] = description


def _describe(schema, *, fact):
    _fields(schema, RELATIONS)
    _fields(
        schema,
        {
            "reading_mode": prompt_text("reading-audit", "reading_mode.fact")
            if fact
            else prompt_text("reading-audit", "reading_mode.not-fact"),
            "listener_answer": prompt_text("reading-audit", "listener_answer.fact")
            if fact
            else prompt_text("reading-audit", "listener_answer.not-fact"),
            "important_limits": prompt_text("reading-audit", "important_limits.fact")
            if fact
            else prompt_text("reading-audit", "important_limits.not-fact"),
        },
    )
    defs = schema.get("$defs", {})
    for name, descriptions in DEFINITIONS.items():
        if name in defs:
            _fields(defs[name], descriptions)
    audit = defs.get("FactAudit" if fact else "ReaderAudit", {})
    audit["description"] = (
        prompt_text("reading-audit", "audit.fact") if fact else prompt_text("reading-audit", "audit.not-fact")
    )
    _fields(audit, COMMON)
    if not fact:
        _fields(
            audit,
            {"overall_judgment": prompt_text("reading-audit", "ReaderAudit.overall_judgment")},
        )
    _fields(
        audit,
        {"claim_checks": prompt_text("reading-audit", "claim_checks")}
        if fact
        else {"judgments": prompt_text("reading-audit", "judgments")},
    )
    decision = defs.get("ClaimCheck" if fact else "ReaderJudgment", {})
    _fields(decision, DECISION)
    _fields(
        decision,
        {
            "claim_types": prompt_text("reading-audit", "claim_types"),
            "verdict": prompt_text("reading-audit", "verdict"),
            "source_refs": prompt_text("reading-audit", "source_refs"),
        }
        if fact
        else {
            "aspects": prompt_text("reading-audit", "aspects"),
            "verdict": prompt_text("reading-audit", "ReaderJudgment.verdict"),
        },
    )
    area = defs.get("FactArea" if fact else "ReaderArea", {})
    _fields(
        area,
        {
            "aspect": prompt_text("reading-audit", "aspect"),
            "status": prompt_text("reading-audit", "status"),
            "decision_ids": prompt_text("reading-audit", "decision_ids.fact")
            if fact
            else prompt_text("reading-audit", "decision_ids.not-fact"),
            "explanation": prompt_text("reading-audit", "explanation"),
        },
    )


def describe_reader(schema):
    describe_reader_fields(schema)
    _describe(schema, fact=False)


def describe_fact(schema):
    _fields(
        schema,
        {
            "findings": prompt_text("reading-audit", "findings"),
            "recommendation": prompt_text("reading-audit", "recommendation"),
            "strengths": prompt_text("reading-audit", "strengths"),
            "revision_scope": prompt_text("reading-audit", "revision_scope"),
        },
    )
    finding = schema.get("$defs", {}).get("SourcedFactFinding", {})
    _fields(
        finding,
        {
            "observation": prompt_text("reading-audit", "observation"),
            "requested_change": prompt_text("reading-audit", "requested_change"),
            "priority": prompt_text("reading-audit", "priority"),
            "preserve": prompt_text("reading-audit", "preserve"),
            "support_labels": prompt_text("reading-audit", "support_labels"),
            "source_read_ids": prompt_text("reading-audit", "source_read_ids"),
        },
    )
    _describe(schema, fact=True)


def describe_dialogue(schema, assignments):
    for definition in schema["$defs"].values():
        props = definition.get("properties", {})
        if "dependent_passages" in props:
            props["dependent_passages"]["description"] = prompt_text("reading-audit", "dependent_passages")
    if any(row["origin"] == "dialogue" for row in assignments):
        schema["properties"]["assignment_results"]["description"] = prompt_text(
            "reading-audit", "assignment_results.dialogue"
        )
        schema["$defs"]["LateFinding"]["properties"]["assignment_ids"]["description"] = prompt_text(
            "reading-audit", "LateFinding.assignment_ids.dialogue"
        )
