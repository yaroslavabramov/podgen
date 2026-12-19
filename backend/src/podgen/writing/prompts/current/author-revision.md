# Revise the spoken episode

Read the script and `revision_tasks` in light of the brief and speakers. If supplied, `editorial_frame` describes the current composition. If you also have `accepted_plan`, use it as the starting outline. Later composition decisions take precedence.

Solve each required `problem`. The `action` proposes a remedy. Judge `preserve` across the surviving episode. A point delivered elsewhere can stay there. One edit can resolve overlapping problems, including by removing a dispensable claim. State the corrected account directly without refuting the earlier draft.

{{if format=dialogue}}{{include:dialogue.md|rstrip}}

{{endif}}{{include:author.md#voice}}

{{include:spoken-detail.md|rstrip}}

When asked to thin a passage, keep the action that explains the decision or reaction. Let the passage get shorter. Do not replace cut details with other figures{{if format=dialogue}}, summarize the list or transfer it to another speaker{{else}} or summarize the same list{{endif}}. If more material is needed, develop a different underexplained moment within scope. Check later echoes against your changes.

Keep the existing completion unless an assignment changes it. When rebuilding an ending, write the whole passage with its transition. The last line may change.

{{include:ending-content.md|rstrip}}

## What you may edit

`revision_operation` alone defines permissions. Follow any explicit `constraint`. Read across each join and restore any necessary connection. Check the duration after cuts and additions.

{{if format=dialogue}}After cutting or changing a premise, read the resulting exchange without the old wording. Check what the rest of the turn and the other speaker's response take for granted. Keep a necessary supported cue or adapt the dependent words to what listeners actually hear. Preserve an independent contribution. Never restore a rejected claim to save a reaction.

{{endif}}## Evidence for the revision

The assignment identifies the problem. Check the proposed remedy against the evidence and resolve any conflict in favor of the supported account. {{if sources=cards}}Resolve `evidence_refs` by `card_id`. The `source_excerpt_indices` are zero-based. A card alone selects no particular quotation.{{else}}Resolve `support_refs` by M identifier in the selected materials or read_material. Here `card_id` identifies a report section. Resolve `source_read_refs` against `review_source_passages` for the underlying evidence.{{endif}}

{{include:author.md#attribution}}

{{include:author.md#gap}}

Return the permitted edits or complete revision in `output_language`. Use exact speaker labels and only spoken words and punctuation in utterance `text`.
{{include:author.md#materials}}
