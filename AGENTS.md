# Working agreement

Be concise and direct. Write review findings as plain text, not inline comments.

Build a complete, reliable product. Ask about product decisions before implementing
them. Existing code, architecture notes and release checklists describe past choices.
Update them when the design changes.

## Product architecture

- Use PostgreSQL and SQLAlchemy for application state. Each step has an
  idempotency key and a saved result. Resume completed work from that result.
- Use Procrastinate as the only queue. Let it own scheduling, claims and retries.
  Keep editorial, research and audio decisions in product code.
- Authenticate users and check workspace roles at the API. Owners and editors
  can start generation. Scope worker inputs to the authorized job and workspace.
- Keep dollar limits and the global stop switch. Use model output limits and
  provider-reported usage. Avoid routine remote token counts and per-service
  request quotas. Do not build user billing.
- Prefer maintained libraries. Remove superseded code, obsolete compatibility
  paths and tests of their internals. This product has no production installations.
- Keep private files isolated between workspaces. Protect URL fetching against
  SSRF. Keep credentials and provider bodies out of logs.

## Working practices

Keep modules cohesive. Verify product behavior, including failures and retries,
with tests appropriate to the change. Put temporary scripts, raw responses and
large exports in `tmp/`. Keep regression inputs in `backend/tests/fixtures/`.
Commit completed work in coherent units and preserve unrelated changes.

Run one heavy Podgen test suite at a time on this machine. Coordinate the slot
with other chats. Do not run paid generation without the user's authorization.

## Agent contracts

- Keep research briefs in `backend/src/podgen/research/prompts/` and writing
  instructions in `backend/src/podgen/writing/prompts/`. Keep packaged schemas
  in the owning module's `schemas/` directory. Check these resources from an
  installed wheel when changing their location.
- Write production system prompts in English. Set the language of scripts and
  other generated text through `output_language` in the user payload. Preserve
  source quotations and identifiers exactly.
- Never truncate semantic fields during persistence. Return an explicit validation
  error when a field exceeds its contract.
- Keep compact model-facing views separate from complete persisted artifacts.
  Expose useful actions, results, and evidence references to models; keep database
  envelopes, provider IDs, duplicate encodings, and transport logs in the technical
  archive rather than automatically placing them in model context.
- When debugging an agent, inspect its actual prompt, payload, tool contract, and
  trace first. Do not add semantic gates before establishing that the agent received
  a sound task, sufficient context, and understandable tools.
- When reviewing a prompt, compare the complete model-facing request with the last
  verified version. State which decisions should change and inspect the resulting
  output at that stage. For planning, read both the plan and its separate review.
- Before a planning experiment, check [previous runs](evals/reports/README.md)
  and the actual planning request. Under [story-planning/1](backend/src/podgen/writing/story_planning.py),
  even a dialogue is planned, reviewed and revised for one narrator. Host characters
  enter at recording. Keep the same planning format for duration comparisons. For
  plan-only runs use `stop_after_plan=True`.

## Interface prototype

`design/ui-mockup/` is a static clickable prototype (no build). Serve it with
`python3 -m http.server 4173 --bind 127.0.0.1` from that directory. State is kept in
`localStorage`; use "Reset demo data" in the prototype panel to start over.
