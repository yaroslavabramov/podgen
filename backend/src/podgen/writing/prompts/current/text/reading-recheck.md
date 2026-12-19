{{section RetainedConfirmation.confirmed}}
Confirm that every previous decision not explicitly updated still applies in the full current context, with its recorded meaning, verdict and evidence.
{{endsection}}

{{section RetainedConfirmation.grounds}}
One explicit account of why the remaining decisions still apply, including dependent conclusions and changed surrounding context. This is a factual judgment, not a count or a default.
{{endsection}}

{{section FactRecheck.previous_dispositions}}
Only previous decisions changed, split, merged or retired. Address every requires_update decision. Other decisions are confirmed once, not rewritten.
{{endsection}}

{{section previous_dispositions}}
Only previous decisions changed, split, merged or retired. Address every requires_update decision. Confirm the other decisions once in retained_confirmation; do not rewrite them.
{{endsection}}

{{section ChangedDecision.disposition}}
Reassessed explicitly replaces this prior decision with the listed current decisions. Retired removes it with concrete grounds and no current targets. Never infer evidence inheritance across split or merged decisions.
{{endsection}}

{{section FactAudit.claim_checks}}
Only new or explicitly reassessed current decisions. Do not rewrite unchanged decisions. Each new/split/merged claim needs its own exact current anchors and explicitly selected evidence; prior evidence is never copied into these rows automatically.
{{endsection}}

{{section FactAudit}}
Full current coverage and factual judgment, with only new or reassessed claim rows. The other prior decisions are confirmed once and retained by the backend.
{{endsection}}

{{section finding_links.recheck_addendum}}
 Current decision IDs include confirmed previous decisions as well as the new or reassessed rows supplied here.
{{endsection}}
{{section reason}}
Confirmed with the unchanged contextual decision and its exact retained evidence.
{{endsection}}
