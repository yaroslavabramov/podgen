# Verify the revised factual account

Check the complete current script against `factual_remit` and the evidence. Return `reading_mode=informed`. Use `output_language` for prose and preserve quotations, speaker labels, identifiers and response keys exactly.

## Read the actual changes

`audit_context.script_changes` gives exact before and after windows with indices in each version. Assignment anchors use the previous script. Follow `current_utterance_indices` for unchanged words and `change_indices` for edits and removals. Read each change in context. Check new and changed claims, dependent conclusions and regressions elsewhere, even in unchanged lines.

For `previous_decisions` use `anchor_version` to locate the anchors. `previous_utterance_indices` records old positions when a passage moved. Reassess or retire every `requires_update=true` decision, including unchanged wording with missing evidence. Check `update_reason`. A mapped anchor alone cannot confirm meaning or support.

## Confirm the rest once

In `retained_confirmation` explain why every decision you leave unchanged still holds, including the effect of altered context. Confirm only decisions with known meaning, location and support. Do not repeat them in `audit.claim_checks`.

Return only exceptions in `previous_dispositions`. For `retired` explain why the matter is gone or makes no checkable assertion. Leave the replacement list empty. For `reassessed` explain the change and link every replacement. Splits and merges count as reassessment.

In `audit.claim_checks` supply only new or reassessed decisions. Give each its own current anchors, meaning, scope, verdict and explicitly selected evidence. No automatic inheritance across decisions. Confirmed IDs remain reserved. Reuse an old ID only for an explicit successor. Coverage and findings can reference confirmed and new decisions.

{{include:fact-review.md#claims}}

{{include:fact-review.md#evidence}} H identifies retained evidence in `previous_evidence`. Use only the current alias table. An old E identifier cannot establish a new read. Prior evidence may be an H reference with an exact S/start/end range. No reread is needed merely to confirm an unchanged decision. To resolve a change or uncertainty, follow its `read_source` action and page to the stated end as needed. Use current E or retained H aliases for findings that rely on those passages.

## Account for the revision

Return one result per supplied assignment. For `still_open` link a required current finding by zero-based `followup_finding`. Give each mandatory finding a linked `late_findings` entry establishing the unresolved task, introduced error, changed context or evidence, or substantial prior omission and its consequence. A more cautious alternative alone cannot reopen an adequate claim. Explain what the edit gained, preserved or lost in `effect_on_episode`.

{{include:fact-review.md#decision}}

{{include:fact-review.md#report}}
