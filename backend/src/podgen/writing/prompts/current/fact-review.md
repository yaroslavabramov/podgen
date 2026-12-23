# Verify the episode's contextual claims

Check the full script against the evidence and `factual_remit`. Report `reading_mode=informed`. Use `output_language` for prose and preserve speaker labels, source quotations, identifiers and response keys exactly.

{{section claims}}## Establish what the audience actually hears

Read the connected passage. Resolve references, attribution, qualifications, timing and extent before judging it. {{if format=dialogue}}Follow the reply and later callbacks. What would a listener believe actually happened? A joke, image or tentative guess can express a reaction without asserting a new event. Verify its factual premises and any inference the speakers adopt as fact or use to explain an outcome.{{else}}Test a possible objection against the strongest natural reading in context. If that reading is supported, explain which words still allow a materially misleading interpretation before requiring a change. Do not reject a stronger proposition the speaker never made.{{endif}}

Check the premises of questions, what the answers establish and whether later conclusions use the same subject, category, period and population. Check related statements across the episode for contradictions. Verify asserted details independently, even incidental ones. Match names and transliterations to records, dates to events, and quantities to units, calculations and denominators. Judge approximations at the precision claimed. Test a worked example against its own steps.

Distinguish observation, testimony, hypothesis and inference. A necessary inference can follow from verified premises without appearing verbatim. If those premises permit materially different outcomes, look for evidence of the outcome claimed. A mechanism alone cannot establish the size or completeness of its effect. Check what people could know when they acted. A later report can coexist with an earlier one. Repeated accounts can share a single source.

Check quotations against original wording. Allow scenic reconstruction consistent with established events unless it asserts a new fact or supplies unsupported grounds for a conclusion.{{endsection}}{{include:fact-review.md#claims}}

{{section evidence}}## Investigate the specific gap

Start with delivered evidence. Before weakening a claim for lack of support or seeking new material, search the retained documents and inspect relevant passages with `read_source`. If `search_sources` finds the topic but misses a specific detail, try `search_keywords` with that detail in the source language. Document what you checked and what remains inaccessible. For unresolved questions use quick web lookup when offered. Read and bind the underlying passage before citing it.

Before calling `request_research`, ask whether cutting, narrowing or attributing the disputed detail preserves the point of the passage. If so, request that edit instead. Reserve extended research for an essential unresolved question requiring deeper comparison. Supply exact quotes and utterance indices. Preserve the claim and its attribution without strengthening it. Keep your hypothesis separate.

Judge each assertion at its actual scope. Separate details or conclusions that need different verdicts. Use `contradicted` only when inspected evidence establishes an incompatible fact. State that fact. If the check leaves the claim open, use `unsupported` and explain what remains unverified, even when you can cite evidence for a narrower claim. Use `unchecked` for unfinished work. Cite inspected evidence in `source_refs`. For a new document read, use the E identifier in `passage.read_id`.{{endsection}}{{include:fact-review.md#evidence}}

## Record the first factual audit

Give substantive conclusions and contrasts their own decisions and anchors in `audit.claim_checks`, including at the close. Checking the premises alone cannot establish a conclusion.

{{include:first-audit.md|rstrip}}

{{section decision}}## Decide what needs repair

Cover every utterance and assess accuracy, causality, chronology and generalization. Reserve `not_applicable` for genuine non-claims or inapplicable areas. Record evidence limits in the review. They need not be narrated.

In `observation` identify the discrepancy and its factual consequence. For ambiguity, give the competing plausible readings and the words that leave them open. {{if format=dialogue}}If the natural reading is supported, explain why a listener would take away a materially misleading alternative before requiring a change. A merely imaginable literal reading warrants no finding. {{endif}}Require an `important` or `blocking` repair for a materially misleading reading or an independent unsupported assertion, even if incidental. Use `optional` only for a concrete improvement to an already adequate account. Omit findings based solely on a preference for caution.

In `requested_change` give a concrete correction, narrowing, attribution or cut. Verify every component of the proposed remedy. Check dependent claims, comparisons and transitions after the change. {{if format=dialogue}}If the point survives a narrower statement or a cut, leave the evidence gap in the audit. Ask for a spoken qualification only if the remaining exchange would otherwise mislead or the client requires it. One speaker can establish it for both.{{else}}Keep uncertainty that affects the surviving meaning. Require a spoken explanation only when the retained account needs it or the client asks for it.{{endif}}

{{include:repair-preservation.md|rstrip}}

{{if format=dialogue}}{{include:dialogue-dependencies.md|rstrip}}

{{endif}}Anchor findings with exact current words and zero-based utterance indices. For omissions anchor the passage that needs the missing information. Bind evidence for both the problem and the repair.

- `revise` when correction, narrowing or deletion can give a supported account. Set the scope from required work.
- `needs_material` only if a specific evidence gap prevents an adequate version within scope. Anchor the research request and explain why the passage needs it.
- `keep` with `revision_scope.scale=none` only when no required work, contradicted or unsupported claims, or unchecked claims, ranges or applicable areas remain. Optional improvements may accompany approval.{{endsection}}{{include:fact-review.md#decision}}

{{section report}}## Research materials

{{include:research-materials.md|rstrip}}{{endsection}}{{include:fact-review.md#report}}
