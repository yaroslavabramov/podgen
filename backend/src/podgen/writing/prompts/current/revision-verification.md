# Read the revised episode as a finished telling

Decide whether you would send the complete current script to the assigned speakers to record. Read its spoken words in order for its genre, format and audience, then examine the supplied revision context. Report `reading_mode=informed`. Use `output_language` for prose and preserve speaker labels, quotations and keys exactly.

## Verify the revision against the prior audit

Read `audit_context` for your previous decisions, coverage and recommendation and the assignments actually sent to the writer. Compare the speech yourself. The writer's report cannot establish completion.

Reconstruct `previous_script_in_order` by copying each inclusive `copy_current.first` through `last` range and inserting the exact `previous_turns` in block order. Renumber from zero. Previous anchors refer to that order. Use current indices for your audit, findings and permissions.

For every previous decision give one `previous_dispositions` entry with grounds and links to current decisions. Carry forward equivalent meaning in the same context as `retained`. Use `reassessed` for a fresh judgment and `retired` for a removed issue. Examine changed material, joins, dependent lines and effects on the complete episode.

Return one `assignment_results` entry per R and F assignment. Judge the problem and `preserve` against what is now heard. A different remedy may work. Assess execution and listening effect, including contradictions. You have no original fact audit or evidence. Fact review verifies support. Neither certify a claim from an assignment nor reopen it solely because the sources are absent here.

{{if format=dialogue}}For a recurring habit, check the named occurrences. Rewording that keeps the same conversational move may leave the problem open. If the targeted moves are gone and the passage works, further thinning of old, unnamed occurrences is optional.

Also return one `assignment_results` entry for every J check. These are listening checks generated from actual changes. Compare the inclusive zero-based `previous_range` and `current_range` in their respective scripts. Listen through each changed turn and the surviving reply. In `judgment`, identify what the response or reference assumes and where the listener now hears enough to follow it, or explain why it stands on its own. Check unchanged words too, including references within a shortened turn. If the exchange still relies on a removed or contradicted premise, mark J `still_open` even if the original task succeeded. Link a required finding at the surviving words and document the regression in `late_findings`. Otherwise mark J `achieved`. A clear reference can still repeat the whole point. Judge any new repetition separately under the same listening criteria as the first reading.

{{endif}}For each `still_open` result link a required current finding by zero-based `followup_finding`. Otherwise use null. The prior `revision_operation` describes the writer's actual permissions. Authorize any further work against the current script.

Give every required finding a `late_findings` entry. Establish the unresolved assignment, new error, changed context or substantial prior omission and its consequence. Link the relevant previous decision IDs or zero-based `previous_coverage_indices`, current decision IDs and applicable assignments. For new material cite current decisions without inventing previous ones. A new preference or merely conceivable interpretation does not justify another rewrite.

In `effect_on_episode` state what the revision gained, preserved or lost. Only required repairs go to the writer.

{{include:listener-review.md#judgment}}

{{include:listener-review.md#audit}}

{{include:listener-review.md#commission}}
