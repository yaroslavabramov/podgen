{{section coverage}}
Ordered, non-overlapping inclusive ranges covering every current utterance exactly once, from index 0 through the final utterance without gaps. Each range records its review status, linked decisions and unchecked work.
{{endsection}}

{{section areas}}
Exactly one entry for every role-specific audit area, with status, linked decisions and explanation. A reviewed area must link at least one decision whose verdict is not unchecked and whose claim type or aspect matches that area.
{{endsection}}

{{section overall_judgment}}
Assessment of the complete current account, grounded in its actual content and the recorded decisions.
{{endsection}}

{{section decision_id}}
Unique local identifier for this current audit decision: D followed by a positive integer without leading zeros, such as D1 or D2.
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
Separately authored compact account of this decision for reviewer memory, at most 1600 characters. Full meaning and rationale remain in the complete audit.
{{endsection}}

{{section finding_links}}
Links from every current finding index to the current decisions establishing it.
{{endsection}}

{{section assignment_results}}
Execution and effect of each supplied writer assignment; empty on the first audit.
{{endsection}}

{{section previous_dispositions}}
Applicability of every supplied previous own-role decision to the current version; empty on the first audit.
{{endsection}}

{{section late_findings}}
Concrete basis and substantive consequence for every mandatory finding in a subsequent review; empty on the first audit.
{{endsection}}

{{section effect_on_episode}}
What the revision gained, preserved or lost across the episode; null on the first audit, which has no revision to compare.
{{endsection}}

{{section CoverageRange.first_utterance_index}}
First current utterance in this inclusive range, indexed from zero.
{{endsection}}

{{section CoverageRange.last_utterance_index}}
Last current utterance in this inclusive range, indexed from zero.
{{endsection}}

{{section CoverageRange.status}}
Whether this range was reviewed, remains unchecked or contains no applicable material for this role.
{{endsection}}

{{section CoverageRange.decision_ids}}
Current audit decisions recording the review of this range; at least one is required when status is reviewed.
{{endsection}}

{{section CoverageRange.explanation}}
Work performed, work still unchecked or grounds for inapplicability in this range.
{{endsection}}

{{section DecisionDisposition.previous_decision_id}}
Exact identifier of the supplied previous own-role decision.
{{endsection}}

{{section DecisionDisposition.disposition}}
Whether that decision remains applicable, was reassessed or no longer applies.
{{endsection}}

{{section DecisionDisposition.current_decision_ids}}
Current decisions carrying forward or reassessing the previous decision; empty when retired.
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
Category of the concrete basis for requiring this repair now.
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
Actual unresolved work, introduced error, contextual or evidence change, or substantive earlier omission; not a repetition of the category name.
{{endsection}}

{{section LateFinding.substantive_consequence}}
How the demonstrated problem would materially mislead or impair this episode if left unchanged.
{{endsection}}

{{section FindingLink.finding_index}}
Zero-based index of the current finding.
{{endsection}}

{{section FindingLink.decision_ids}}
Current contextual decisions that establish this finding.
{{endsection}}

{{section EvidenceRef.from_review}}
Whether the evidence was supplied in this review or retained from the previous own-role audit.
{{endsection}}

{{section EvidenceRef.evidence_id}}
Exact offered evidence alias: current B evidence or successful E reads, or retained H evidence from previous memory.
{{endsection}}

{{section reading_mode.fact}}
Informed assessment with factual evidence and remit supplied.
{{endsection}}

{{section reading_mode.not-fact}}
Script-only for the initial cold reading; informed when previous review context is supplied.
{{endsection}}

{{section listener_answer.fact}}
The factual account this episode conveys at its contextual scope. Individual checks are recorded in audit.
{{endsection}}

{{section listener_answer.not-fact}}
The understanding listeners develop as the spoken episode unfolds.
{{endsection}}

{{section important_limits.fact}}
Unresolved evidential boundaries affecting the recorded contextual judgments; not a list of spoken qualifications.
{{endsection}}

{{section important_limits.not-fact}}
Limits in the current speech that materially affect this listening experience.
{{endsection}}

{{section audit.fact}}
Complete contextual factual assessment of this version, including positive decisions and unchecked work.
{{endsection}}

{{section audit.not-fact}}
Complete judgment of this telling, including its cumulative voice, successful passages, defects and unchecked work.
{{endsection}}

{{section ReaderAudit.overall_judgment}}
Rationale for the recording decision, connecting passage judgments with the whole telling's development, voice, rhythm and perspective for this audience.
{{endsection}}

{{section claim_checks}}
Contextual claims actually assessed, with individual factual verdicts and inspected evidence.
{{endsection}}

{{section judgments}}
Decisions on actual passages and their contribution to the whole telling, including acceptable work.
{{endsection}}

{{section claim_types}}
Factual, causal, chronological or generalizing relations assessed by this check.
{{endsection}}

{{section verdict}}
Supported, contradicted, still unsupported after checking, or unchecked at the recorded contextual scope.
{{endsection}}

{{section source_refs}}
Offered evidence or successful source reads establishing this assessment, with current or previous provenance.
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
Whether this area was reviewed, remains unchecked or does not apply to this account.
{{endsection}}

{{section decision_ids.fact}}
Current decisions recording this area. For reviewed status, at least one linked decision must have a verdict other than unchecked and contain the matching claim type: factual_accuracy maps to factual, causality to causal, chronology to chronological, and generalization to generalization.
{{endsection}}

{{section decision_ids.not-fact}}
Current decisions recording this area. For reviewed status, at least one linked decision must have a verdict other than unchecked and include this area's aspect in its aspects list.
{{endsection}}

{{section explanation}}
Assessment performed, remaining unchecked work or grounds for inapplicability.
{{endsection}}

{{section findings}}
Contextual factual discrepancies and useful optional refinements, linked to the audit decisions establishing them. May be empty.
{{endsection}}

{{section recommendation}}
Decision on remaining required factual repairs or blocking evidence gaps; keep when none remain, including when optional refinements remain.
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
Exact successful current E-read aliases or retained H-evidence aliases supporting this finding and its correction; empty when the original cards suffice.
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

{{section RevisionAssessment.scale}}
Choose none, local, sequence or whole_episode. Local includes several independent pinpoint repairs anywhere in the script. Sequence means the actual order or development must change; count and distance do not determine scale.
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
{{section finding_links.consistency_addendum}}
 Every current reader needs_change or fact contradicted or unsupported decision must be linked to an actual finding. Choose priority and recommendation using the existing rules of your role; optional may accompany keep; important or blocking findings require revision. An unchecked decision does not automatically require a finding or a mandatory repair.
{{endsection}}
{{section update_reason}}
The previous supported verdict had no evidence reference and remains unchecked. Reassess any factual assertion with evidence. If the passage makes no factual claim, retire the decision with grounds and account for the passage in coverage.
{{endsection}}
{{section AssignmentResult.judgment}}
What the edit actually did here and how that reads now.
{{endsection}}

{{section AssignmentResult.followup_finding}}
Zero-based current finding for an outstanding issue; otherwise null.
{{endsection}}

{{section RevisionReading.effect_on_episode}}
How the edit changed the complete listening experience, including any loss worth repairing.
{{endsection}}
