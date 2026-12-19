# Writing instructions

Everything a writing model reads is here, not in Python.

- `current/<role>.md` — the system instructions of each role. `composition.py`
  assembles them: `{{include:file.md}}`, `{{section name}}…{{endsection}}`
  blocks and `{{if sources=…}}` variants for the source mode.
- `current/text/<name>.md` — short wording used while building a request:
  schema field descriptions, tool descriptions, tool messages, conversation
  cues and the audition scene. Each block is

      {{section Model.field}}
      Exact wording.
      {{endsection}}

  Code reads a block with `prompt_text("<name>", "<key>")`. A few blocks are
  templates with `{placeholders}` filled by `str.format`.

| Role | File |
| --- | --- |
| Planner / plan revision | `planner.md` / `plan-revision.md` |
| Plan editor and its dedicated readings | `plan-editor.md`, `plan-editing/` |
| Author / revision | `author.md` / `author-revision.md` |
| Listener / fact review | `listener-review.md` / `fact-review.md` |
| Repeated listener / fact review | `revision-verification.md` / `fact-verification.md` |
| Anchor and link repair | `anchor-repair.md` / `reader-link-repair.md` |
| Conversation recording | `record-opening.md`, `record-teller.md`, `record-listener.md` |

System instructions are English; `output_language` in the payload selects the
language of generated text. A run's manifest pins the complete instruction text
and schemas, so editing a file changes new runs only.
