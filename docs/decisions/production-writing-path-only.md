# One writing path: production/1

Status: accepted, 2026-12-18

Context. The code carried historical behavior profiles, an informed three-stage
review, raw author materials, role projections V1–V8, older reader, fact and
recheck schemas, and replay of saved runs, mostly to keep old experiments
reproducible.

Decision. Writing uses `production/1`: projection V9, own planning with
`plan-editorial/2`, a draft, two independent readings (reading audit:
`listener-experience/14`, `fact-revision/5`, `editorial-recheck/3`) and up to two
revisions. A manifest pins its prompts and schemas so a run resumes on what it
started with. Runs created before this layout are not supported.

Consequences. An experiment changes the current prompts or model profiles and
compares new runs; old prompts live in git history. Do not add version switches
to keep old runs replayable.
