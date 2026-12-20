# Writing and editorial evaluation

Use `podgen.writing_cli` to run the writing stages against a saved research packet. It also supports replaying a specific draft or inspecting a model-facing request without calling a provider. For a new episode that needs research and audio, use the [episode coordinator](../docs/operations/running-an-episode.md).

A writing run has a persistent ID. The planner proposes a plan, a separate editor reviews it, and the author receives the approved version. After the first draft, a listener editor reviews the spoken text and a fact reviewer checks its claims against the available sources. Both read the revised script before reaching a decision. Production uses the model profiles pinned to that run. The saved material, plan, scripts and both reviews are available individually.

## Choose the research packet

Every writing run reads a frozen research packet: the report, its sections and the retained sources. Take the `author_ref` and `case_id` from `manifest.json` in the writing export of an existing episode, or prepare a packet from a completed hosted research run with `research-materials-prepare --input CONFIG.json --out shared-ref.json`. The configuration follows `CompleteResearchPreparation` in [preparation.py](src/podgen/research/materials/preparation.py). The commands below run from the repository root and keep their files in a local working directory that may contain private source material.

```sh
export PODGEN_DEMO_DIR="$(pwd)/tmp/writing-demo"
CASE="assignment key of the packet"

pgwrite() {
  uv run --directory backend python -m podgen.writing_cli \
    --project "$PROJECT_UUID" --actor "$ACTOR_UUID" \
    --objects "$OBJECT_STORE" "$@"
}
```

Save the packet reference as `$PODGEN_DEMO_DIR/shared-ref.json`.

## Register profiles and preview the request

These commands record three profiles locally. The provider names, model IDs and supported roles below match the production behavior in this checkout.

```sh
pgwrite profile-create --provider anthropic --model claude-opus-5-5 \
  --context-limit 200000 --output-limit 24576 --reasoning-effort medium \
  --roles writer --out "$PODGEN_DEMO_DIR/writer.json"

pgwrite profile-create --model gpt-6.1-sol --context-limit 200000 \
  --output-limit 24576 --reasoning-effort medium --roles planner \
  --out "$PODGEN_DEMO_DIR/planner.json"

pgwrite profile-create --model gpt-6.1-terra --context-limit 200000 \
  --output-limit 24576 --reasoning-effort medium --roles editorial_reviewer plan_reviewer \
  --out "$PODGEN_DEMO_DIR/reviewer.json"

PREVIEW_UUID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
pgwrite preview --run-id "$PREVIEW_UUID" --case "$CASE" --stage plan \
  --shared-ref "@$PODGEN_DEMO_DIR/shared-ref.json" \
  --profile "@$PODGEN_DEMO_DIR/planner.json" --out "$PODGEN_DEMO_DIR/plan-preview.json"
```

The preview contains the request body, its UTF-8 byte counts and the role-specific schema. It reads local records; the provider client and token-count endpoint are unused. To preview the draft, pass `--stage draft`, the writer profile and either `--approved-plan` or `--fixed-ref` with an exported accepted plan. To preview a later stage, supply its accepted input objects as described in [the stage reference](schemas/README.md#preview-inputs). A preview bound to an existing run uses its pinned schemas and instructions.

## Run an evaluation

Live model calls require provider credentials for the chosen profiles, available to the process as `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` or loaded using the global `--env-file` option. Create a fresh run ID for each new writing task and retain it for recovery.

```sh
RUN_UUID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
RUN_DIR="$PODGEN_DEMO_DIR/$RUN_UUID"

pgwrite run --run-id "$RUN_UUID" --case "$CASE" --plan-mode own-plan \
  --author-ref "@$PODGEN_DEMO_DIR/shared-ref.json" \
  --writer-profile "@$PODGEN_DEMO_DIR/writer.json" \
  --reviewer-profile "@$PODGEN_DEMO_DIR/reviewer.json" \
  --planner-profile "@$PODGEN_DEMO_DIR/planner.json" \
  --plan-reviewer-profile "@$PODGEN_DEMO_DIR/reviewer.json" \
  --export-dir "$RUN_DIR"
```

- For a planning-only evaluation, add `--stop-after-plan` to this command before running it. When the plan passes, inspect `planning-clearance.json` and compare the plan with its separate review. A subsequent `resume` on the same ID begins writing.
- For a plan accepted in an earlier run, save its reference with `pgwrite accepted-plan-export --run-id PLAN_RUN_UUID --out "$PODGEN_DEMO_DIR/plan-ref.json"`. Then use `--plan-mode fixed-plan --fixed-plan-input-ref "@$PODGEN_DEMO_DIR/plan-ref.json"` and omit the two planning profiles.
- For a saved script, import a complete `WriteOutput` using `pgwrite script-import --file "$SCRIPT_FILE" --out "$PODGEN_DEMO_DIR/script-ref.json"`. Use a new run ID, `--plan-mode fixed-plan` and `--initial-script-ref "@$PODGEN_DEMO_DIR/script-ref.json"`. The cycle begins with the two readings of the supplied text. A fixed plan reference is optional on this path.

The standard allowance is one plan revision and up to two script revisions. For priced production profiles a fresh manifest pins a default **$5 writing budget** and the cumulative share reserved for each stage group. Hosted research and speech synthesis have separate accounting. Other runs use their pinned limits. The journal records provider counts, cache usage, reservations and completed receipts. See budget and recovery.

## Inspect results and recover a run

```sh
pgwrite inspect --run-id "$RUN_UUID" --export-dir "$RUN_DIR"
```

Read `review-result.md` for the episode decision, then compare `draft.txt` and `revise-1.txt` with the reader and factual reviews for those exact versions. Successful independent readings publish `final.txt` and `final.json`. The run records `review_status=keep` and `status=completed_unaccepted`. The episode coordinator can then synthesize audio; release approval is a separate decision. A request for more material or an exhausted revision allowance retains the candidate and the reason in `review-outcome.json`. Private exports carry the exact manifest, inputs, model responses and attempt history. Export directories are bound to one project and run.

`resume` can perform paid work. A completed run reuses its saved result. For an interrupted run, inspect `run.json` and the failed invocation first. A confirmed unsent refusal is retried on resume. An uncertain submission remains blocked until the existing result is recovered or its fate is established. Existing recoveries include:

```sh
pgwrite resume --run-id "$RUN_UUID" --export-dir "$RUN_DIR"
```

Resume replaces a refused or unacknowledged request automatically within the technical recovery limit. An anchor repair selects from supplied passages only and preserves the original review and rejected response. After a dollar refusal, resume with `--retry-total-input-budget REFUSED_INVOCATION_UUID --max-total-usd N`. `continue-editorial` explicitly extends a finished evaluation.

Runs created before the current writing path are not supported; start a new run.
