# Explicit episode editorial continuation

A real episode exhausted its two ordinary script revisions. The last revision introduced a false historical-first claim in one ending utterance. Both independent readings identified the same new defect. The existing automatic final-local-repair rule correctly refused it because it covers previously missed issues, not revision-introduced errors. Native editorial continuation already supported a third pass, but episode orchestration had no explicit operator admission for that case.

Added a separate episode admission service. It owns the episode lease, native continuation construction, an immutable evaluator authorization and an atomic update of the current writing command. It preserves the original material scope and accepted plan, records a reason and explicit added resources, and retains the native three-revision ceiling. Exact retries reuse admission. Stale revisions, mismatched episode/author inputs, concurrent execution, changed authorizations and lost membership are rejected. The existing automatic eligibility rule remains unchanged. Episode execution recognizes the explicitly admitted third pass when accounting completed revisions.

No production prompt, model configuration, archived response or original command was edited. The third pass runs the ordinary revision and both independent readings. It never regenerates the original research, plan or dialogue, and cannot publish an unkept script as an assembled episode.

## Validation and measurements

- New PostgreSQL end-to-end tests: 2 passed. Two rejected native revisions, explicit admission, one native continuation, two keeps and audio assembly; no repeated research, plan, draft or source acquisition. Tests also cover exact replay, changed authorization, stale state, concurrent lease ownership and membership removal.
- Existing episode production and automatic final-local eligibility tests: 9 passed.
- Ruff and diff checks pass. Tests use tracked fixtures and run without `tmp/` artifacts.
- Actual admission on the stopped episode: 68 SQL statements, zero provider calls, 1.206s, 9,305,339B traced peak memory. This measures the complete `authorize` boundary, including source validation, native command construction and atomic publication. Object byte traffic was not instrumented. Raw measurements and operator scripts are in `tmp/episode-finish/`.
- The source run had 6,547,698 input and 182,246 output tokens in its cumulative usage ledger. The added input allowance is 2,953,394: enough to retain the existing charged input and admit 600,000 further tokens above it. This preserves completed work rather than resetting its accounting. The separately authorized parent USD ceiling remains recorded in the native cost-retry receipt.

Before this change the episode stopped despite the independently supported native third pass; no episode-level admission operation existed. The new boundary adds no work to an ordinary generation beyond reading its in-memory revision allowance. Its one-time validation uses the current source run's bounded native continuation history; it introduces no cache or repeated network operation.

At this report's creation the actual continuation was running its independent rereadings. Its final result and downstream speech/recognition remain to be verified; passing the fixture does not establish completion of the real episode. Unrelated recording/opening changes were preserved and excluded from the live qualified source tree.
