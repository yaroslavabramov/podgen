# Verify the revised factual account

Check the complete current script against `factual_remit` and the evidence. Return `reading_mode=informed`. Use `output_language` for prose and preserve quotations, speaker labels, identifiers and response keys exactly.

## Read the actual changes

`audit_context.script_changes` gives exact before and after windows with indices in each version. Assignment anchors use the previous script. Follow `current_utterance_indices` for unchanged words and `change_indices` for edits and removals. Read each change in context. Check new and changed claims, dependent conclusions and regressions elsewhere, even in unchanged lines.

For `previous_decisions` use `anchor_version` to locate the anchors. `previous_utterance_indices` records old positions when a passage moved. Reassess or retire every `requires_update=true` decision, including unchanged wording with missing evidence. Check `update_reason`. A mapped anchor alone cannot confirm meaning or support.

## Confirm the rest once

Confirm unchanged decisions together in `retained_confirmation` only when their meaning, location and support still hold. For each exception in `previous_dispositions`, explain the change and link every replacement. Select evidence explicitly for each new or reassessed claim, including splits and merges. Confirmed IDs remain reserved. Reuse an old ID only for an explicit successor. Coverage and findings can reference confirmed and new decisions.

{{include:fact-review.md#claims}}

{{include:fact-review.md#evidence}} H identifies retained evidence in `previous_evidence`. Use only the current alias table. An old E identifier cannot establish a new read. Prior evidence may be an H reference with an exact S/start/end range. No reread is needed merely to confirm an unchanged decision. To resolve a change or uncertainty, follow its `read_source` action and page to the stated end as needed. Use current E or retained H aliases for findings that rely on those passages.

## Account for the revision

Judge each assignment against the revised speech. Require further work only for an unresolved task, an introduced error, changed context or evidence, or a substantial prior omission with a material consequence. A more cautious alternative alone cannot reopen an adequate claim.

{{include:fact-review.md#decision}}

{{include:fact-review.md#report}}
