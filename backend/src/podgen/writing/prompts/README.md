# Writing instructions

Edit production instructions here. [stage_prompt](../../runtime/requests/role_request.py)
assembles fresh writing requests for the manifest and preview. Existing runs
use pinned instructions. The two hosts record a dialogue draft. The author
revises the resulting conversation.

- Shared roles live in `current/`. Listener readings and the revising author
  use `current/<format>/`, where `<format>` is `solo` or `dialogue`. `composition.py`
  expands `{{include:file.md}}`, `{{section name}}…{{endsection}}` blocks
  and `{{if format=…}}` variants. Recording prompts and dedicated plan
  readings are read as complete files.
- `current/text/<name>.md` contains field descriptions, tool wording, cast
  defaults, conversation cues and the voice preview text. Read a named block with
  `prompt_text("<name>", "<key>")`. Templates use `{placeholders}`.

      {{section Model.field}}
      Exact wording.
      {{endsection}}

| Role | File |
| --- | --- |
| Planner / plan revision | `planner.md` / `plan-revision.md` |
| Plan editor and its dedicated readings | `plan-editor.md`, `plan-editing/` |
| Author / revision | `author.md` / `<format>/author-revision.md` |
| Listener / fact review | `<format>/listener-review.md` / `fact-review.md` |
| Repeated listener / fact review | `<format>/revision-verification.md` / `fact-verification.md` |
| Anchor and link repair | `anchor-repair.md` / `reader-link-repair.md` |
| Conversation recording | `record-teller.md` starts the story, then `record-listener.md` can respond at each pause |

Shared instructions have a single owner.

| Shared text | Owner | Included by |
| --- | --- | --- |
| What an ending may be | `ending-content.md` | planner, plan editor, draft author, dialogue revision and listener |
| Scene reconstruction | `plan-authorship.md` | planner, plan revision, plan editor |
| Precision and callbacks | `spoken-detail.md` | draft author, dialogue revision and both dialogue listener readings |
| Solo endings, precision and callbacks | `solo/spoken-detail.md` | solo revision and both solo listener readings |
| Attribution of disagreements and worked example | `author.md#disagreement` | author, author revision, both listener readings |
| Listener judgment, audit record, commissioning | `<format>/listener-review.md#judgment`, `#audit`, `#commission` | repeated listener reading |
| Listening to the hosts | `listener-dialogue.md` | first dialogue reading only. The recheck covers assigned occurrences and regressions |
| Opening of a first audit | `first-audit.md` | dialogue listener, fact review |
| Claim scope, evidence, repairs and report reading | `fact-review.md#claims`, `#evidence`, `#decision`, `#report` | repeated fact review |
| Preserving meaning in a repair | `repair-preservation.md` | all four readings |
| Dependent replies | `dialogue-dependencies.md` | dialogue readings |
| Voice, attribution, evidence gaps | `author.md#voice`, `#attribution`, `#gap` | dialogue revision |
| Selected materials | `author.md#materials` | both revision formats |
| Brief, evidence checks, task, section selection | `planner.md#brief`, `#evidence`, `#task`, `#selection` | plan revision |
| Reading research materials, tool operation | `research-materials.md`, `durable-tools.md`, `research-navigation.md` | roles with research tools |

Keep editorial criteria in the role and field requirements in the form.
Only rechecks describe previous decisions and assignment outcomes. Plan and
script rechecks share the assignment fields. For the author, `text/revision.md`
supplies the instructions pinned with each edit form. The request includes the
reply rule only for an offered reply opening.

Each ordinary solo revision includes the duration estimate. When the text
is below the minimum, the writer receives the target, the plan and all
required corrections together. Both reviewers check the resulting script
before the next decision. A short script with both approvals still needs
the user's consent for synthesis after the ordinary revisions run out.

A section that its own file also uses is defined in place and included right
after its definition.

System instructions are in English. `output_language` selects the language of
generated text. The Russian style examples are supplied only with an authored
Russian draft. Research briefs are in [research/prompts](../../research/prompts/).
