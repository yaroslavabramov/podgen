# Working agreement

Be concise and direct. Ask about product decisions before implementing them.
This product has no production installations: remove superseded code and
compatibility paths instead of keeping them. Decisions that the code does not
explain are in [docs/decisions](docs/decisions/README.md); read the relevant
record before changing that area.

## Commands

Run from `backend/` unless noted.

- Install: `uv sync --locked --all-extras` (tests need the `browser` extra).
- Services: `docker compose -f compose.yaml up -d` (PostgreSQL 17 + pgvector on
  55440, MinIO on 59091), then `uv run alembic upgrade head`.
- Tests: `PODGEN_TEST_DATABASE_URL=<migrated test db> uv run pytest -q`
  (about 6 minutes). Without the variable, database tests are skipped.
  `PODGEN_TEST_S3_ENDPOINT` and `PODGEN_TEST_MIGRATIONS=1` enable the S3 and
  migration tests. One file: `uv run pytest -q tests/test_x.py`.
- Lint: `uv run ruff check src tests migrations` and `uv run ruff format src tests`.
- Frontend (`frontend/`): `npm test`, `npx tsc -b`.
- After changing canonical contract models:
  `uv run python -m podgen.schema_export --out ../contracts/generated`.

Run one full backend suite at a time on this machine; other chats share it.
Never run paid generation without the user's authorization.

## Gotchas

- A new migration also needs the head revision in
  `src/podgen/web/service/status.py` and grants for new tables in
  `deploy/privileges.sql`.
- A writing manifest pins its prompts and schemas. Editing a prompt affects new
  runs only; resume uses the pinned text.
- `runtime/evaluation` is offline tooling (previews, exports). API and worker
  code must not import it; `tests/test_architecture.py` enforces the module
  boundaries.
- `writing_inputs` records what a run admitted. It is not an access check.

## Product rules

- Model-facing wording never lives in Python. Writing instructions are in
  `backend/src/podgen/writing/prompts/current/`, research instructions in
  `backend/src/podgen/research/prompts/`; schema and tool descriptions, tool
  messages and conversation cues are named blocks in their `text/` folders,
  read with `prompt_text` / `research_text`.
- Production system prompts are in English. The language of generated text is
  set by `output_language` in the payload. Preserve source quotations and
  identifiers exactly.
- Never truncate semantic fields when persisting. Fail with a validation error.
- Give models compact views: useful actions, results and evidence references.
  Keep database envelopes, provider IDs and transport logs in the archive.
- When debugging an agent, read its actual prompt, payload, tools and trace
  before adding checks. When changing a prompt, compare the complete request
  with the last verified one and read the resulting output; for planning read
  both the plan and its review. Check [previous runs](evals/reports/README.md)
  before an experiment.
- Record the decision in the relevant existing report with the change. Identify
  the reference output, reused inputs, experimental overrides and any manual
  edits. Verify the product request before marking a change integrated. Keep
  open decisions visible when condensing reports.
- Keep private files isolated between workspaces, fetch URLs through the SSRF
  guard, and keep credentials and provider bodies out of logs.
- Test product behavior, not internals
  ([decision](docs/decisions/tests-protect-behavior-not-internals.md)).

## Files

Put temporary scripts, raw responses and exports in `tmp/`. Put regression
inputs in `backend/tests/fixtures/`. Record measured conclusions in
`evals/reports/`. Commit completed work in coherent units and keep unrelated
changes. `design/ui-mockup/` is a static prototype: serve it with
`python3 -m http.server 4173 --bind 127.0.0.1` from that directory.
