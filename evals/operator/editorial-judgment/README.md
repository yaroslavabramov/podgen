# Plan and research operators

These offline tools build requests for a saved plan or research run. They make no provider calls.

## Copyedit a saved plan

The [copyedit instruction](copyedit-plan-qualifications.md) asks for exact replacements in the listener-facing prose. It receives the complete plan and, when available, its chosen concept and internal notes. Score an edit by reading the resulting passage. The two plans, repeated readings and independent controls are documented in the [plan review record](../../reports/editorial.md#plan-review).

Run these commands from the checkout root. The first builds a Responses request. The second applies the returned JSON object containing `edits` to the same original candidate and writes a new plan. Both commands are offline.

```sh
backend/.venv/bin/python evals/operator/editorial-judgment/prepare_plan_copyedit.py candidate.json request.json --language ru
backend/.venv/bin/python evals/operator/editorial-judgment/apply_plan_copyedit.py candidate.json edits.json edited-plan.json
```

## Recheck an actual planner revision

[The revision recheck](plan_recheck.py) takes the request for the complete revised candidate, the previous plan, and the actual tasks delivered to the planner. Each reading examines its own required tasks and can report consequences elsewhere.

The [full-plan comparison](../../reports/editorial.md#plan-review) explains the decision to keep the planner responsible for revisions. The recheck uses the same instruction as the production editor.

## Preview a research comparison

Run `PYTHONPATH=backend/src backend/.venv/bin/python evals/operator/editorial-judgment/prepare_research.py PATH_TO_MANIFEST` from the repository root. Use an initial research export's `manifest.json`. This reads the original assignment and renders the current [research instructions](../../../backend/src/podgen/research/prompts/dossier-v2.md) as Exa and Valyu input fields. It makes no provider calls. To inspect the original submission, read the exported `request.txt`.
