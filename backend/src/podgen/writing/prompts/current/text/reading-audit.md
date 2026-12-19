{{section coverage}}
Ordered inclusive ranges covering every utterance once, from index 0 to the end without gaps or overlaps.
{{endsection}}

{{section areas}}
One entry per audit area, including unchecked and inapplicable areas.
{{endsection}}

{{section overall_judgment}}
Assess the complete factual account using the recorded decisions.
{{endsection}}

{{section decision_id}}
Unique local ID, D followed by a positive integer without leading zeros, e.g. D1.
{{endsection}}

{{section anchors}}
Exact current spoken words locating the assessed passage.
{{endsection}}

{{section contextual_meaning}}
What the connected passage conveys to this audience in the surrounding account.
{{endsection}}

{{section context_scope}}
The subject, time, extent, attribution and surrounding context to which this decision applies.
{{endsection}}

{{section rationale}}
Grounds for this decision at its recorded contextual scope.
{{endsection}}

{{section memory_summary}}
Separate summary of this decision for the next reading, at most 1600 characters. Keep the full rationale in the audit.
{{endsection}}

{{section finding_links.reader}}
Use each zero-based finding index once. Link the judgments that establish its specific problem. Every needs_change judgment must appear in a link. An unchecked judgment alone requires no finding.
{{endsection}}

{{section finding_links.fact}}
Link every finding to its supporting decisions. Every contradicted or unsupported claim requires a link to an important or blocking repair.
{{endsection}}

{{section recommendation.fact}}
Keep requires complete checks and no required repairs. Revise when a supported correction or cut is possible. Use needs_material only for a blocking evidence gap.
{{endsection}}

{{section assignment_results}}
One result per supplied assignment.
{{endsection}}

{{section previous_dispositions}}
One entry per previous listener decision.
{{endsection}}

{{section late_findings}}
One entry per mandatory finding, explaining why it requires action now.
{{endsection}}

{{section effect_on_episode}}
What the revision gained, preserved or lost across the episode.
{{endsection}}

{{section CoverageRange.first_utterance_index}}
First utterance index in this range.
{{endsection}}

{{section CoverageRange.last_utterance_index}}
Last utterance index in this range.
{{endsection}}

{{section CoverageRange.status}}
Review status for this range.
{{endsection}}

{{section CoverageRange.decision_ids}}
Decisions for this range. Link at least one when reviewed.
{{endsection}}

{{section CoverageRange.explanation}}
Work performed, work left unchecked or reason this range is inapplicable.
{{endsection}}

{{section DecisionDisposition.previous_decision_id}}
Exact identifier of the supplied previous own-role decision.
{{endsection}}

{{section DecisionDisposition.disposition}}
Whether this decision still applies in context, changed or no longer applies.
{{endsection}}

{{section DecisionDisposition.current_decision_ids}}
All successor decisions. Empty when retired.
{{endsection}}

{{section DecisionDisposition.context_assessment}}
Comparison of the previous and current meaning, surrounding context and applicable evidential basis.
{{endsection}}

{{section DecisionDisposition.reason}}
Why this previous decision is retained, reassessed or retired.
{{endsection}}

{{section LateFinding.finding_index}}
Zero-based index of the current mandatory finding.
{{endsection}}

{{section LateFinding.reason_kind}}
Basis for requiring this repair now.
{{endsection}}

{{section LateFinding.previous_decision_ids}}
Previous own-role decisions relevant to this finding and its reassessment.
{{endsection}}

{{section LateFinding.previous_coverage_indices}}
Zero-based previous coverage entries locating work that was unchecked or omitted.
{{endsection}}

{{section LateFinding.assignment_ids}}
Exact supplied writer assignments whose unresolved problems bear on this finding.
{{endsection}}

{{section LateFinding.current_decision_ids}}
Current decisions demonstrating the problem and its present scope.
{{endsection}}

{{section LateFinding.grounds}}
Describe the specific problem beyond naming its category.
{{endsection}}

{{section LateFinding.substantive_consequence}}
How leaving it unresolved would mislead listeners or impair the episode.
{{endsection}}

{{section FindingLink.finding_index}}
Zero-based index of the current finding.
{{endsection}}

{{section FindingLink.decision_ids}}
Current contextual decisions that establish this finding.
{{endsection}}

{{section EvidenceRef.from_review}}
Use current for all evidence on this first reading.
{{endsection}}

{{section EvidenceRef.evidence_id}}
Exact B alias for supplied evidence or E alias for a successful source read.
{{endsection}}

{{section listener_answer.fact}}
The factual account this episode conveys at its contextual scope. Individual checks are recorded in audit.
{{endsection}}

{{section listener_answer.reader}}
The understanding listeners develop as the spoken episode unfolds.
{{endsection}}

{{section important_limits.fact}}
Unresolved evidential boundaries affecting the recorded contextual judgments; not a list of spoken qualifications.
{{endsection}}

{{section important_limits.reader}}
Limits in the current speech that materially affect this listening experience.
{{endsection}}

{{section audit.fact}}
Full first review, including supported claims and unfinished checks.
{{endsection}}

{{section audit.reader}}
Whole-episode assessment including strengths, defects and unchecked work.
{{endsection}}

{{section ReaderAudit.overall_judgment}}
Rationale for the recording decision, connecting passage judgments with the whole telling's development, voice, rhythm and perspective for this audience.
{{endsection}}

{{section claim_checks}}
One decision for each contextual claim assessed.
{{endsection}}

{{section judgments}}
Decisions on actual passages and their contribution to the whole telling, including acceptable work.
{{endsection}}

{{section claim_types}}
Factual, causal, chronological or generalizing relations assessed by this check.
{{endsection}}

{{section verdict.checked}}
Use supported for a claim established by the evidence or contradicted for an incompatible account. Cite at least one source.
{{endsection}}

{{section verdict.unresolved}}
Use unsupported after an inconclusive check or unchecked for unfinished work. Neither establishes falsity or permits keep.
{{endsection}}

{{section source_refs}}
Inspected evidence for this decision.
{{endsection}}

{{section aspects}}
Aspects of the listening experience assessed by this decision.
{{endsection}}

{{section ReaderJudgment.verdict}}
Whether this passage is acceptable, needs a concrete change or remains unchecked.
{{endsection}}

{{section aspect}}
Role-specific area of the complete audit.
{{endsection}}

{{section status}}
Review status for this area.
{{endsection}}

{{section decision_ids.fact}}
For a reviewed area link at least one decision with a verdict other than unchecked and the matching type. Map factual_accuracy to factual, causality to causal, chronology to chronological and generalization to generalization.
{{endsection}}

{{section decision_ids.reader}}
For a reviewed area link at least one judgment covering its aspect with a verdict other than unchecked.
{{endsection}}

{{section explanation}}
Assessment performed, remaining unchecked work or grounds for inapplicability.
{{endsection}}

{{section findings}}
Contextual factual discrepancies and useful optional refinements, linked to the audit decisions establishing them. May be empty.
{{endsection}}

{{section strengths}}
Supported wording and useful factual contributions to retain.
{{endsection}}

{{section revision_scope}}
Editable scale and ranges needed for required factual repairs and their dependent passages; none when no required repair remains.
{{endsection}}

{{section observation}}
Current contextual claim, its demonstrated discrepancy from inspected evidence, and the consequence for factual understanding.
{{endsection}}

{{section requested_change}}
Concrete repair and supported meaning the revised passage should convey, including dependent claims and joins.
{{endsection}}

{{section priority}}
Severity of the demonstrated contextual discrepancy: required important or blocking work, or an optional refinement of an already adequate account.
{{endsection}}

{{section preserve}}
Essential supported meaning, factual conditions and useful contribution to retain. May be empty.
{{endsection}}

{{section support_labels}}
Exact offered card IDs supporting this finding; historical cards without card_id use their offered label keys.
{{endsection}}

{{section source_read_ids}}
Read aliases supporting the finding and correction. Empty only when the original cards suffice.
{{endsection}}

{{section dependent_passages}}
Quote all passages that must change with this repair. Outside explicit permissions only a reply opening can be adjusted together with its edited setup.
{{endsection}}

{{section assignment_results.dialogue}}
One result per writer assignment and per dialogue continuity check. For each J check use achieved or still_open.
{{endsection}}

{{section LateFinding.assignment_ids.dialogue}}
Supplied writer assignment or dialogue check IDs relevant to this finding.
{{endsection}}
{{section DependentPassage.reason}}
Why this passage must change with the addressed repair.
{{endsection}}

{{section RevisionAssessment.dependent_passages}}
Explicitly addressed dependent passages; no automatic neighboring-text permission. Empty when none are needed.
{{endsection}}

{{section SequenceRange.anchors}}
First and last editable utterances, in that order. Quotes identify the boundaries; the complete inclusive range is authorized.
{{endsection}}

{{section PinpointAssessment.scale}}
Local includes multiple independent pinpoint repairs at any distance; whole_episode explicitly authorizes recomposing the complete telling.
{{endsection}}

{{section SequenceAssessment.sequence_ranges}}
Explicit editable sequences; do not infer their boundaries from scattered findings. Text outside them remains protected except separately addressed local repairs.
{{endsection}}
{{section update_reason}}
The previous supported verdict had no evidence reference and remains unchecked. Reassess any factual assertion with evidence. If the passage makes no factual claim, retire the decision with grounds and account for the passage in coverage.
{{endsection}}
{{section AssignmentResult.judgment}}
What the edit actually did here and how that reads now.
{{endsection}}

{{section AssignmentResult.followup_finding}}
For still_open use the zero-based index of a required current finding. Otherwise use null.
{{endsection}}
