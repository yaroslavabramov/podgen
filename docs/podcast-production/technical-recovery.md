# Resuming writing

Procrastinate owns the hosted job lock. The standalone CLI locks its run in
PostgreSQL. Both read the saved attempts in stage order, skip optional stages
with no attempts and continue from the first unfinished stage. A completed stage
already has its output and usage. A prepared retry already has its request.

The gateway saves the submission state, failure reason and usage changes in
the same transaction. It classifies provider refusals when the reply arrives.
The worker reads these fields on resume. It opens the archive for the actual
response, conversation or tool results needed by the unfinished stage.

| Saved state | Action on resume |
| --- | --- |
| Complete local reply | Validate the saved reply against the request and continue. |
| Known remote ID | Retrieve it if the local reply is incomplete. A transient retrieval error stops this attempt. |
| Lost acknowledgement or unavailable response | Ordinary foreground calls allow up to two technical replacements per stage. A temporary background reader needs its original response. |
| Explicit provider credit refusal | Resume replaces the refused request once credit is available. This counts as a technical replacement. |
| Local spending limit reached | [Raise the limit](input-budget-recovery.md) before continuing. |
| Rejected editorial output | Apply the relevant editorial repair rules. |

A process that stops after writing a submission intent may have sent the call.
The intent alone cannot authorize an automatic replacement. If the provider
processed an unacknowledged call, replacing it may incur a second charge.
The original reservation remains until its outcome is known.

The [retry function](../../backend/src/podgen/runtime/editorial/retry.py)
derives the new invocation ID from its parent, copies the failed request and
preserves the previous tool results. The stage may resume at a later model
turn without issuing the earlier source reads again. The spending switch
and the monetary limit apply to each new submission.

## Editorial recovery in a new episode

Episode preparation pins `episode-editorial/1`. After two ordinary revisions
across the episode, both independent readings may commission one more ordinary
targeted repair when all remaining required findings identify local passages.
A regression introduced by a revision can qualify. Both readers recheck the
result before audio work starts. Unresolved findings or a request for new
material during this final pass stop production with the reason recorded.

The repair shares the existing writing run, saved plan, USD allowance and
receipts. A separate writing run for new research material inherits the
remaining authorized USD allowance after earlier writing receipts. An increase
authorized at a budget stop applies to the episode's cumulative writing total.
