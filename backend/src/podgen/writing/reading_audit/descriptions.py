"""Describe the final audit form for each role, including the factual recheck."""

from podgen.writing.prompts.text import text as prompt_text


def _fields(schema, *names, source="reading-audit", prefix="", **aliases):
    """Ordinary keys match their fields. Shared or role-specific keys are explicit."""
    fields = schema["properties"]
    for name in names:
        fields[name]["description"] = prompt_text(source, prefix + name)
    for name, key in aliases.items():
        fields[name]["description"] = prompt_text(source, key)


def _common(schema, *, role, audit, decision, area):
    defs = schema["$defs"]
    _fields(
        schema,
        listener_answer=f"listener_answer.{role}",
        important_limits=f"important_limits.{role}",
        finding_links=f"finding_links.{role}",
    )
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


def describe_assignment_result(definition):
    """Plan and script rechecks explain the same assignment outcome."""
    _fields(definition, "judgment", "followup_finding", prefix="AssignmentResult.")


def describe_revision(schema, *, fact):
    """First readings have no assignments or prior decisions to explain."""
    defs = schema["$defs"]
    _fields(schema, "assignment_results", "late_findings", "effect_on_episode")
    _fields(schema, "previous_dispositions", source="reading-recheck" if fact else "reading-audit")
    describe_assignment_result(defs["AssignmentResult"])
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
    disposition = defs["ChangedDecision" if fact else "DecisionDisposition"]
    _fields(
        disposition,
        "previous_decision_id",
        "current_decision_ids",
        "context_assessment",
        "reason",
        prefix="DecisionDisposition.",
    )
    if fact:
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
    _common(schema, role="fact", audit="FactAudit", decision="ClaimCheck", area="FactArea")
    _fields(schema, "findings", "strengths", "revision_scope", recommendation="recommendation.fact")
    _fields(defs["SourcedFactFinding"], "observation", "requested_change", "priority", "preserve")
    _fields(
        defs["SourcedFactFinding"],
        "support_labels",
        "source_read_ids",
        source="research-tools",
    )
    audit_source = "reading-recheck" if recheck else "reading-audit"
    _fields(defs["EvidenceRef"], "from_review", "evidence_id", prefix="EvidenceRef.", source=audit_source)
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
    definitions = schema["$defs"]
    _fields(definitions["PinpointAssessment"], "dependent_passages")
    _fields(
        definitions["SequenceAssessment"], "dependent_passages", sequence_ranges="dialogue.sequence_ranges"
    )
    _fields(definitions["SequenceRange"], anchors="dialogue.anchors")
    if any(row["origin"] == "dialogue" for row in assignments):
        schema["properties"]["assignment_results"]["description"] = prompt_text(
            "reading-audit", "assignment_results.dialogue"
        )
        schema["$defs"]["LateFinding"]["properties"]["assignment_ids"]["description"] = prompt_text(
            "reading-audit", "LateFinding.assignment_ids.dialogue"
        )
