# Source retrieval benchmark

This operator runs the production PostgreSQL search adapters and local ONNX models. It makes no writing, research or speech requests. Use a **disposable migrated database** with pgvector in `PODGEN_TEST_DATABASE_URL`. Each run creates a test project with its own source projections. Discard the database after testing. See [local model setup](../../../docs/podcast-production/source-search.md).

From the repository root, run each command separately.

```sh
backend/.venv/bin/python evals/operator/source-search/benchmark.py
backend/.venv/bin/python evals/operator/source-search/benchmark.py --version v1
```

The default set restores the 13 questions, source order and five reference answers from revision `78093823`. Its seven primary texts live in this checkout. The current profile uses streaming windows and passage grouping. The v1 option selects the preserved original bounded profile using the installed runtime. It does not check out old code.

The extended set tests 30 formulations against 11 passages. Run with `--retained DIRECTORY` to select this set. The directory must contain each original UTF-8 document named by its SHA-256 digest followed by `.txt`. The local December 14 export is in `tmp/2026-12-14-search-audit/texts/`. The texts are excluded from Git. The extended set fixes the document so an incorrect choice of source cannot explain the ranking. The cable and Pisa pairs use the archived query then a manually written Russian question. The medicine set has three original planner queries, the editor's query, five manual questions and the later planner query, in that order.

The operator writes `results.json` beneath the printed run directory under `tmp/` after all cases finish. Ranks start at one. Missing markers have null ranks. Compare individual queries across runs, since two changes can cancel out in a total.

| Field | Meaning |
| --- | --- |
| `ranked_window` | First ranked window containing a marker in the target document, even beyond page one |
| `branch_ranks`, `fusion_rank` | Component and combined positions of that window before final ranking, where available |
| `first_page_window` | First returned window containing the marker |
| `preview` | First preview text actually displaying the marker |
| `opened` | First proposed read location that includes the marker in the next 2,400 characters |

A marker is a reference phrase, matched after case folding and whitespace normalization. A preview can be helpful without containing that phrase. The default read may also reach text just outside the ranked window. None of these measures demonstrates that the planner read, understood or used the passage. For that, inspect tool traces, the plan and the independent review together.
