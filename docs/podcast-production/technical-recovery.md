# Technical recovery of writing calls

The ordinary `resume` operation recovers the first submitted, technically interrupted stage in the same run. It skips absent optional planning stages and keeps completed plans, scripts and readings. No invocation UUID, additional permission or new run is required. The run advisory lock covers reconciliation, replacement admission and execution.

Recovery first checks the locally archived completed response, validating its model, metadata and known `provider_response_id` through the same gateway path as the original response. A valid local completion requires no provider access. If the archive is incomplete, recovery retrieves the known response. A transient retrieve failure stops recovery without creating a replacement. A definitive unavailable response (404, 410 or a provider's explicit unsupported retrieval result) permits replacement. Submitted calls without an acknowledgement can also receive a linked replacement. Output validation failures, refusals and exhausted content budgets do not qualify as technical failures.

The immutable replacement request records `technical-recovery/1`, the original request and invocation, physical-turn evidence, actor and a maximum of two technical replacements per stage. These replacements are separate from the two author revisions and any address repair. The original ambiguous attempt and its usage reservation remain intact. Every replacement is counted and checked against the existing context, role, run and elapsed budgets. Subsequent resumes reuse the admitted attempt; they do not create another child of the same parent.

A transient failure during input-token counting can also receive a linked replacement. Admission requires one count intent bound to the exact stored request, one transient count error, and no count acknowledgement, generation submit or response. The unsent turn has no generation usage or reservation; earlier completed turns remain charged once. Configuration, validation and budget failures do not qualify through this path.

For a tool-enabled stage, the replacement starts at the exact interrupted model turn. Its full stored conversation includes prior model output and completed tool results. Source receipts retain their E-identifiers; completed source reads are not executed again. Model-turn and tool-call limits continue from the original position.

Existing manifests, prompts, schemas and outputs are not upgraded. The recovery policy is pinned in the appended authorization record. Export includes every attempt, its events and replacement authorization, with unknown usage still reported. Apply migration `0021_technical_recovery` before using this recovery path.

After an extended operator stop, `resume --max-elapsed-seconds N` explicitly
authorizes an absolute elapsed ceiling above the frozen original limit. Each
increase is an immutable, actor/run/manifest-bound `resume-elapsed-authorization/1`
record; repeating the same ceiling is idempotent. The original manifest and
`created_at`, model configuration, token budgets and revision limits remain exact.
Without a new flag, resume uses the last authorized ceiling, or the original
ceiling if none exists. Export includes `elapsed-authorizations.json` and the
effective ceiling. Migration `0029_elapsed_authorizations` indexes these records
by project and run; guard checks do not reload them at every provider/tool call.

Lightweight checks: `backend/tests/test_technical_recovery.py`, `backend/tests/test_source_tool_runtime.py`, `backend/tests/test_source_tool_recovery.py`. PostgreSQL integration checks: `backend/tests/test_technical_recovery_runtime.py`; run serially with the other Podgen database tests.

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

## Explicit editorial continuation of an archived episode

An operator may admit the native third editorial pass with
`podgen.episodes.production.editorial_recovery.authorize(journal,
expected_revision=..., reason=..., additional_input=..., additional_output=...)`.
This applies to an episode prepared before `episode-editorial/1` and stopped with
`independent_review_revision_limit_exhausted`. It does not relax the automatic
late-local-repair rule or bypass either independent reading.

The episode lease prevents concurrent admission/execution. Native continuation
validation preserves the source outcome, accepted plan, prompts, models and
cumulative three-revision ceiling. The immutable evaluator authorization and the
new current writing command commit atomically. An exact replay reuses admission;
changed authorization, stale revisions and lost membership fail explicitly.
Ordinary episode execution then performs one revision and both readings before
synthesis. This is an operator Python API; there is no extra user-facing step.

## Terminal repetition in an archived episode

If a third native revision exhausts its editorial cycle, an operator can admit
one terminal cut. The current saved reading pair must contain a factual
`keep` and one required reader finding for repetition, with one exact editable
quote inside a turn, local scope and no dependent edits or research requests.
The quote defines the only permitted edit. The author reads the script and
chooses whether to delete that passage or decline with a reason. A decline is
saved and stops the episode. If the author makes the cut, both independent
readings must approve the resulting script before ordinary audio synthesis.

```sh
uv run --project backend python -m podgen.episode_cli \
  --reference-state INSTALLATION_JSON --run-id EPISODE_UUID \
  continue-editorial --terminal-cut --expected-revision REVISION \
  --reason "Resolve the remaining repetition identified by the reader." \
  --additional-input-tokens 600000 --additional-output-tokens 60000
```

Use the episode `status` command to get `revision`. Admission requires a
paused episode or one that needs attention. It creates no model calls and
preserves the pause. Then use the episode `resume` command. Admission reuses
the prior prompts, profiles, script, readings and accepted plan. Its USD
ceiling, when priced, is the tightest remaining allowance across the writing
ancestry. Token allowances are explicit for historical token-budget runs.
The third outcome remains immutable, and the terminal child cannot seed another
continuation. Ordinary `continue-editorial` retains its three-revision limit.
