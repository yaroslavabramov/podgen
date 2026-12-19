"""Describe the final audit form for each role, including the factual recheck."""

from podgen.writing.prompts.text import text as prompt_text


def _fields(schema, *names, source="reading-audit", prefix="", **aliases):
    """Ordinary keys match their fields. Shared or role-specific keys are explicit."""
    fields = schema["properties"]
    for name in names:
        fields[name]["description"] = prompt_text(source, prefix + name)
    for name, key in aliases.items():
        fields[name]["description"] = prompt_text(source, key)


def _common(schema, *, role, audit, decision, area, recheck=False):
    defs = schema["$defs"]
    _fields(
        schema,
        "assignment_results",
        "late_findings",
        "effect_on_episode",
        reading_mode=f"reading_mode.{role}",
        listener_answer=f"listener_answer.{role}",
        important_limits=f"important_limits.{role}",
        finding_links=f"finding_links.{role}",
    )
    _fields(schema, "previous_dispositions", source="reading-recheck" if recheck else "reading-audit")
    _fields(defs[audit], "coverage", "areas")
    _fields(
        defs[decision],
        "decision_id",
        "anchors",
        "contextual_meaning",
        "context_scope",
        "rationale",
        "memory_summary",
    )
    _fields(defs[area], "aspect", "status", "explanation", decision_ids=f"decision_ids.{role}")
    _fields(
        defs["CoverageRange"],
        "first_utterance_index",
        "last_utterance_index",
        "status",
        "decision_ids",
        "explanation",
        prefix="CoverageRange.",
    )
    _fields(defs["FindingLink"], "finding_index", "decision_ids", prefix="FindingLink.")
    _fields(
        defs["LateFinding"],
        "finding_index",
        "reason_kind",
        "previous_decision_ids",
        "previous_coverage_indices",
        "assignment_ids",
        "current_decision_ids",
        "grounds",
        "substantive_consequence",
        prefix="LateFinding.",
    )
    disposition = defs["ChangedDecision" if recheck else "DecisionDisposition"]
    _fields(
        disposition,
        "previous_decision_id",
        "current_decision_ids",
        "context_assessment",
        "reason",
        prefix="DecisionDisposition.",
    )
    if recheck:
        _fields(disposition, source="reading-recheck", disposition="ChangedDecision.disposition")
    else:
        _fields(disposition, disposition="DecisionDisposition.disposition")


def describe_reader(schema):
    defs = schema["$defs"]
    _common(schema, role="reader", audit="ReaderAudit", decision="ReaderJudgment", area="ReaderArea")
    _fields(
        schema,
        "revision_scope",
        "strengths",
        "recommendation",
        findings="reader.findings",
        source="editorial-input",
    )
    _fields(defs["EditorialFinding"], "observation", "requested_change", "preserve", source="editorial-input")
    audit = defs["ReaderAudit"]
    audit["description"] = prompt_text("reading-audit", "audit.reader")
    _fields(audit, "judgments", overall_judgment="ReaderAudit.overall_judgment")
    _fields(defs["ReaderJudgment"], "aspects", verdict="ReaderJudgment.verdict")


def describe_fact(schema, *, recheck):
    defs = schema["$defs"]
    _common(schema, role="fact", audit="FactAudit", decision="ClaimCheck", area="FactArea", recheck=recheck)
    _fields(schema, "findings", "strengths", "revision_scope", recommendation="recommendation.fact")
    _fields(
        defs["SourcedFactFinding"],
        "observation",
        "requested_change",
        "priority",
        "preserve",
        "support_labels",
        "source_read_ids",
    )
    _fields(defs["EvidenceRef"], "from_review", "evidence_id", prefix="EvidenceRef.")
    _fields(defs["ClaimCheck"], "claim_types", "source_refs")
    audit = defs["FactAudit"]
    _fields(audit, "overall_judgment")
    if recheck:
        audit["description"] = prompt_text("reading-recheck", "FactAudit")
        _fields(audit, source="reading-recheck", claim_checks="FactAudit.claim_checks")
    else:
        audit["description"] = prompt_text("reading-audit", "audit.fact")
        _fields(audit, "claim_checks")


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
