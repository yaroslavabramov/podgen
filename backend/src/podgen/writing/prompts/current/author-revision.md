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

`revision_operation` alone defines permissions. Follow any explicit `constraint`. In targeted mode use only the operations and locations offered. In sequence mode return complete replacement `utterances` for each edited `range_id`, including everything to keep in order. Within the range you can merge, move or remove material to rebuild the passage. Keep speech outside the offered locations intact. In structural mode return the complete revised episode. Read across each join and restore any necessary connection. Check the duration after cuts and additions.

{{if format=solo}}A `revision_operation.shortfall` is a required whole-script assignment, including when `revision_tasks` is empty. Aim for `target_words` in the finished speech, allowing for all cuts. Keep effective passages. Use the sources and any supplied outline to develop events, evidence or explanations that the script compressed or omitted. Give the listener something new to understand. Repeating a conclusion, adding qualifications or inventing detail cannot fill the gap. If evidence is missing, use the available research tools or request the material you need.

{{endif}}{{if format=dialogue}}After cutting or changing a premise, read the resulting exchange without the old wording. Check what the rest of the turn and the other speaker's response take for granted. Keep a necessary supported cue or adapt the dependent words to what listeners actually hear. Preserve an independent contribution. Never restore a rejected claim to save a reaction.

A text target with `reply_to` covers the opening of a reply. Use it only to repair a dependency broken by your edit to that zero-based preceding turn in the same revision. That turn must have its own direct text edit or be inside a replaced sequence. An insertion or another conditional reply edit cannot authorize it. Leave a reply that still works untouched.

{{endif}}## Evidence for the revision

The assignment identifies the problem. Check the proposed remedy against the evidence and resolve any conflict in favor of the supported account. {{if sources=cards}}Resolve `evidence_refs` by `card_id`. The `source_excerpt_indices` are zero-based. A card alone selects no particular quotation.{{else}}Resolve `support_refs` by M identifier in the selected materials or read_material. Here `card_id` identifies a report section. Resolve `source_read_refs` against `review_source_passages` for the underlying evidence.{{endif}}

{{include:author.md#attribution}}

{{include:author.md#gap}}

Return the permitted edits or complete revision in `output_language`. Use exact speaker labels and only spoken words and punctuation in utterance `text`.
{{include:author.md#materials}}
