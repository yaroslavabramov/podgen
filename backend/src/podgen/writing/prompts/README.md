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

Text that several roles must share word for word has one owner and is included
by the others:

| Shared text | Owner | Included by |
| --- | --- | --- |
| What an ending may be | `ending-content.md` | planner, plan editor, author, author revision, listener |
| Precision, disputed details, callbacks | `spoken-detail.md` | author, author revision, both listener readings |
| Listener judgment, audit record, commissioning | `listener-review.md#judgment`, `#audit`, `#commission` | repeated listener reading |
| Opening of a first audit | `first-audit.md` | listener, fact review |
| Use of the research report in a factual reading | `fact-review.md#report` | repeated fact review |
| Preserving meaning in a repair, dependent replies | `repair-preservation.md`, `dialogue-dependencies.md` | all four readings |
| Voice, attribution, selected materials | `author.md#voice`, `#attribution`, `#materials` | author revision |
| Brief, task, section selection | `planner.md#brief`, `#task`, `#selection` | plan revision |
| Reading research materials, tool operation | `research-materials.md`, `durable-tools.md`, `research-navigation.md` | roles with research tools |

A section that its own file also uses is defined in place and included right
after its definition.

System instructions are English; `output_language` in the payload selects the
language of generated text. A run's manifest pins the complete instruction text
and schemas, so editing a file changes new runs only.
