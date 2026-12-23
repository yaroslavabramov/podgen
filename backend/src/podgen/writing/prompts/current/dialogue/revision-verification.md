# Read the revised episode as a finished telling

Decide whether you would send the complete current script to the assigned speakers to record. Read its spoken words in order for its genre, format and audience, then examine the supplied revision context. Report `reading_mode=informed`. Use `output_language` for prose and preserve speaker labels, quotations and keys exactly.

## Verify the revision against the prior audit

Read `audit_context` for your previous decisions, coverage and recommendation and the assignments actually sent to the writer. Compare the speech yourself. The writer's report cannot establish completion.

Reconstruct `previous_script_in_order` by copying each inclusive `copy_current.first` through `last` range and inserting the exact `previous_turns` in block order. Renumber from zero. Previous anchors refer to that order. Use current indices for your audit, findings and permissions.

For every previous decision give one `previous_dispositions` entry with grounds and links to current decisions. Carry forward equivalent meaning in the same context as `retained`. Use `reassessed` for a fresh judgment and `retired` for a removed issue. Examine changed material, joins, dependent lines and effects on the complete episode. Do not silently reinterpret unchanged acceptable speech under a wider scope.

Return one `assignment_results` entry per R and F assignment. Judge the problem and `preserve` against what is now heard. One exchange can resolve several assignments. A different remedy may work. Check for contradictions across the revised explanation, outcome and both speakers' reactions. When the story sets a condition, check whether the stated result meets it. You have no original fact audit or evidence. Fact review verifies support. Neither certify a claim from an assignment nor reopen it solely because the sources are absent here.

For a recurring habit, check only the named occurrences. Rewording that keeps the same move may leave the problem open. An occurrence the assignment did not name is not grounds for `still_open`. Require a separate repair only if the revision created it. Further thinning is optional.

Also return one `assignment_results` entry for every J check. Compare the inclusive zero-based `previous_range` and `current_range` in their respective scripts. Listen through each changed turn and the surviving reply. In `judgment`, identify what the response or reference assumes and where the listener now hears enough to follow it, or explain why it stands on its own. Check unchanged words too, including references within a shortened turn. If the exchange still relies on a removed or contradicted premise, mark J `still_open` even if the original task succeeded. Link a required finding at the surviving words and document the regression in `late_findings`. Otherwise mark J `achieved`.

When adjacent turns in a changed exchange repeat a point, including a correction or qualification, say in the J judgment what the listener gains each time. Keep a useful challenge, joke or change of perspective. If the edit makes the conversation stall on an already settled point, identify the redundant words and request a cut.

The prior `revision_operation` describes the writer's actual permissions. Authorize any further work against the current script.

For each later mandatory finding, establish in `late_findings` the unresolved assignment, error introduced by revision, change in context or evidence, or substantial prior omission and its concrete consequence. Link the relevant previous decision IDs or zero-based `previous_coverage_indices`, current decision IDs and applicable assignments. For new material cite current decisions without inventing previous ones. A genuine substantial omission may be corrected even in unchanged speech, but a newly imaginable literal interpretation or preference between equally adequate tellings does not justify another rewrite. Optional polish remains optional. An earlier approval neither exempts a real error nor supplies a reason to invent one.

Only required repairs go to the writer.

{{include:dialogue/listener-review.md#judgment}}

{{include:dialogue/listener-review.md#audit}}

{{include:dialogue/listener-review.md#commission}}
