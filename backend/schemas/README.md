# Writing contracts

A writing run reads one frozen research packet: the assignment, the hosted research report split into sections, and the retained sources. The assignment sets the language, speakers, format, target duration and acceptable duration range. An own-plan run starts from the packet alone. A fixed-plan run also receives a plan accepted in an earlier run.

## Published schemas

| Contract | Definition |
| --- | --- |
| Planning model responses | [plan](planning-output.current.schema.json), [plan review](plan-review-output.current.schema.json) |

The active run freezes its inputs, including their exact source references and bytes.

## Preview inputs

`writing_cli preview` builds a role request locally. Use the common `--run-id`, `--case`, `--profile`, `--shared-ref` and `--out` options from the [walkthrough](../WRITING-EVALUATION.md). Supply contract objects in JSON files without an archive's outer `output` wrapper.

| Stage | Additional input |
| --- | --- |
| `plan` | The research packet |
| `plan-review` or `plan-review-revised` | `--candidate` |
| `plan-revise` or `plan-target-repair` | `--candidate` and `--plan-review` |
| `draft` | Exactly one of `--approved-plan` and `--fixed-ref` |
| `reader-review` or `fact-review` | `--draft` |
| `revise-1` or `revise-2` | `--draft`, `--reader-feedback` and `--fact-feedback`; a supplied `--composition` can carry forward the current narrative choices |
| `anchor-repair` | `--draft` and `--feedback` |

Preview preserves the full request and reports its size. A live run estimates input locally, reserves output and tool cost against its pinned per-stage dollar budget, and settles provider-reported usage.

## Model-facing views and replay

The run manifest records its projection, role-specific schema versions, prompts and input bindings. A saved run keeps these versions on resume. Older manifests without `role_projection_version` use their original `/1` projection. Unsupported versions fail before a provider call. The submitted response and its validated, persistent representation remain available separately.

For the author, the accepted plan supplies the main question, listener promise, route and contributions expected of each speaker. For reviewers, the packet depends on the reading task and its pinned schema. See [independent readings](independent-readings.md), [addressed revisions](addressed-script-revision.md), the v7 script handoff and editorial choices and reference examples.
