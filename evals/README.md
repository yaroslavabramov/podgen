# Evaluating Podgen

Use these materials to test a particular decision in the production workflow. A first reader sees the spoken text without the research. A fact-checker traces a spoken claim to its source. A listener compares recordings of the same passage without seeing the voice or provider name. Each exercise keeps the operator's key separate from the input being evaluated.

| To investigate | Start here |
| --- | --- |
| Can a search locate a known answer, and can the planner see it before opening a result? | [Local retrieval benchmark](operator/source-search/README.md) |
| Can an editor copyedit or recheck a saved plan, and how is a research comparison assembled? | [Plan and research operators](operator/editorial-judgment/README.md) |
| Does a narrator preserve words, emphasis and cadence? | [Audio fixtures](audio/README.md) and [listening protocol](audio/listening/protocol.md) |

[Evaluation decisions](reports/README.md) explain which alternatives were tested and why they were kept or rejected. Write raw provider responses, recordings and full exports to a private run directory under `tmp/`. Reproducible comparisons record the exact script, source versions, model profile, request, stage verdict and usage. A provider-free preview verifies the input a model would see. A verdict or a synthetic duration estimate cannot establish what a human listener heard.

The English guides describe how to use the material. Russian scripts, role inputs and evaluation keys retain the language and bytes used in the experiment. Third-party documents have their own provenance and notices. See the [benchmark source notices](operator/source-search/sources/README.md).
