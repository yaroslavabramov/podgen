# Research and retrieval decisions

These are observations from the December 2026 runs. The production guide describes the current implementation.

## Research breadth

The provider comparison started with a broad history topic. A later assignment explicitly asked how attitudes varied across cultures and eras. A change of question changes the editorial task. Compare providers on the same question and inspect what the planner actually read.

| Experiment | Evidence | Decision |
| --- | --- | --- |
| Ask Gemini to devise the entire research strategy | The freer brief exposed fewer independent lines of inquiry in this sample. A longer assignment alone also tended to preserve the same outline. | Keep the [broad brief](../../backend/src/podgen/research/prompts/dossier-v2.md). Ask for material, competing accounts and gaps. Leave selection and order to the planner. |
| Switch the first investigation to Exa or Valyu | Valyu Standard surfaced useful material on the short brief. Exa Medium added geography on the long one. High effort did not consistently improve discovery. Across topics the preference changed. | Keep Gemini for the initial dossier. Neither a lower share of US chapters nor one provider's best result established a general winner. |
| Give each new lead a time allocation before investigating | Selecting a narrow story early gave follow-ups more of that story. In eight of ten plans an instruction to consider alternatives was already present. | Let the planner investigate focused questions early. Do not commit airtime to a lead before seeing its evidence. |
| Require local discovery before allowing a follow-up | One full plan was thinner. Another found a passage outside the overview, rejected it, retained the same chapters and failed review. | Restore early follow-ups. A tool being called first does not establish better story selection. |

On 15 December a saved Gemini dossier and four Exa Low investigations led to an accepted eight-chapter plan estimated at 56:45. The Ibadan study restored participants' motives. China dropped out. Two selected reports reached the narrator. This improved one perspective while leaving the coverage problem open. Compare [the resulting conversation](editorial.md#long-form) separately from research quality.

## Research prompt review, 19 December

Kept the initial dossier and Exa question instructions. The planner can
explore independent leads before assigning minutes. Its revision first reads
retained evidence. The card-only planner no longer receives a request for
an unavailable research tool. The script-bound researcher still quotes
inspected text and now also writes `why_unconfirmed` in the requested language.

The existing X report catalog uses `next_page` to locate more entries. The
text of a single report continues at `next_start`. The factual reader now
distinguishes the two. No provider or search settings changed. Checks used
local responses and archived requests.

### Planner selection on the hour brief, 19–20 December

Run `d0e04218` reused the 15 December assignment, Gemini report, 94 source
entries and 88 retained documents. A fresh store excluded earlier follow-ups.
The product writing service stopped at planning. Sol and Terra used the
original model settings. Only the unused writer profile needed the current
Anthropic adapter. No prompt overrides or manual edits.

Of 42 requests reconstructed against `eb909584`, four changed. Only the
plan and plan-revise instructions differed in each case. The planner's
opening grew from 27 to 86 words while its full instructions fell from
1,131 to 1,045. The planner could investigate alternatives in any order
and was asked to check the best original before dismissing a promising
lead for weak evidence. The first request matched the preview apart from run,
invocation and turn identifiers. The 15 December request also differed in
response schema, so the live comparison cannot isolate this rewrite.

The planner opened 38 distinct documents, including the first 9,600
characters of S46 and S48. It treated China as another instance of the
Moche example about the limits of interpreting an image. It missed
Cahill's reading of a musical allusion around offset 19,350 in S48.
Three 14 December plans reached that passage on the same inputs. Opening
a document alone is a poor measure of whether a lead was investigated.

Four self-contained Exa Low questions returned 14 findings. The planner
read nine of their linked documents and selected all four reports.
The frozen writer preview contained those full reports and seven sections
of the original dossier. No local E/R receipts appeared in the plan.
The first supplemental report still contained garbled words absent from
the museum catalog and the plan.

The editor caught two repetitive Roman epigrams, a thin comparison with
Kinsey and missing context for Clinton. Revision cut Rome from 8:00 to
6:20. The last two US acts grew from 17:00 to 18:40 of the planned hour.
The final survey measured experience. The earlier Ibadan survey had asked
about motives. The general review accepted the revision. Qualification
readings returned seven, four and four notes. The last four were advisory
after the targeted edit. The service cleared the plan with no required work.

Writing cost $2.282965 for 56 calls, including two rejected revision
checkpoints. Exa receipts added $0.114. Planning on 15 December cost
$1.881027 including follow-ups. No script or audio ran here. Keep the clearer brief
and source handoff. Breadth remains open. Evaluate whether an alternative
changes the answer before treating shared source types as repetition.

### When the planner saves its notes, 20 December

The local estimate introduced in `e8083dec` tokenized the entire request,
including opaque reasoning envelopes. On turn 16 of `d0e04218` it counted
108,872 tokens against 74,753 reported. A forced save replaces the running
conversation with a short note. The planner can reopen the archive, but
the final turn no longer sees all the passages it has read.

For an ordinary Responses continuation the window now uses the preceding
input and output usage plus a local estimate of the new tool results.
At a restart or change of tools, the local estimate excludes opaque
reasoning envelopes. The submitted request retains them. The reservation
still covers at least the full wire estimate. No remote count was added.

Replayed 113 archived first-plan turns on the same Gemini assignment.
Across 93 ordinary continuations the estimate exceeded reported input
by 34–1,496 tokens. On the five 14–15 December runs the first forced save
matched the recorded turn in all five cases. Counting the serialized request
would have saved 2–4 turns early. At both forced saves in `d0e04218`,
restoring ordinary tools and removing the save directive gave estimates
of 92,649 and 77,658 against a threshold of 112,448. A replay cannot predict
what the model would have done after continuing at either point.

### First plan only, 20 December

Run `dcb9c71b` used the same assignment, Gemini material and settings as
the initial plan of `d0e04218`. The operator called the production `plan`
stage directly and rejected any other stage before dispatch. The submitted
first request matched the product preview apart from identifiers. Against
the previous submission only the exploration instructions and identifiers
changed. No prompt override or manual edit. The window calculation also
changed during this comparison.

The first search looked for women's own accounts. The planner read the
first Exa Low report on Lewinsky and three linked documents. It opened 36
distinct documents overall. On turn 7 the previous estimate of 130,219
would have forced a save. The new estimate was 102,512 and reported input
was 101,925. The planner requested a second Exa Low report on Moche vessels
and continued S47. It only opened the first 9,600 characters of S48.

OpenAI rejected the first forced save on turn 8 with HTTP 400
`invalid_prompt`. The response identified no specific passage. No notes,
plan or editorial decision were produced. The second report completed
but the planner never read it. The journal permitted no technical retry.
Eight completed turns cost $0.319533 and the two Exa receipts totaled
$0.059. The journal retained another $0.980760 as a reservation for the
refusal without a usage receipt. The change in search behavior is
observable. Its effect on the finished plan remains untested.

### Choosing where to read, 20 December

In `d0e04218` and `dcb9c71b` the same query in Aquinas, question 154,
returned identical previews and positions for all six hits. The earlier
planner waited and opened the suggested range at 53,832. The latest issued
both calls in one response, before seeing any positions or even the length.
Its read at 39,000–48,600 missed all six. The 14 December search retest
also jumped without a search, but from an open copy of the same text with
known length. That read at 50,000 reached the requested material.

An offline check of 655 successful source reads in 18 prior first plans
(297 reads in six plans on this Gemini input) found eight reads paired
with a search scoped to the same document. Six opened the beginning, one
covered two earlier hits and one extended a previous read backwards.
None repeated the new pattern. Commit `55e0f35a` removed the reminder to
open search hits at `read_start` from the role. Both recent runs still
had it in the tool description. Neither the edit nor this passage can
be identified as the cause of the refusal.

### Reading by reference, 20 December

The source reader now accepts one reference. An S identifier opens the
beginning. A search returns links to matching passages. A read can offer
links to adjoining text. A recheck can reopen an exact retained H passage.
A link issued by a parallel search cannot be used until the following turn.
The journal retains exact positions and evidence receipts across restarts.
Report sections, supplemental reports and URL reads also use links. Work
history uses pages. Independent calls can still run together.

Rebuilt the first planner request from the same Gemini input as
`dcb9c71b`. Only four reading tools and the run, invocation and turn IDs
changed. Offline replay of that run and the 18 previous plans checked
189 search responses. All 1,116 ranked hits kept their preview and mapped
to the original document and suggested reading position. All six Aquinas
previews matched the saved source text from 14 December. The first link
opens at 54,542. Local provider doubles exercised replay, rejected guessed
links, adjacent pages and the fact recheck. No prompt overrides, manual
output edits, paid calls or new plan. The refusal remains unexplained.

The research reader keeps its 9,600-character default page. Of the 655
earlier reads, 339 specified an end. Holding all old starts fixed and
taking a default page each time would return 5,119,549 characters instead
of 3,944,988 (+29.8%). This isolates page size. Actual link choices,
follow-up reads and cost need a live comparison.

### Search instructions by role, 20 December

At `950894d9` the shared reader told every role to cite document reads.
The tests checked tool availability and fields but missed this instruction.
Keep citation policy in the factual audit section shared by the first
check and rechecks. The reader now explains how to locate a passage in a
known document and when to wait for a result.

All 189 archived searches above sent five arguments. None used a second
page. Keep query and scope on `search_sources`. Use `continue_search` with
a returned link for further matches or grouped originals. The backend
retains the original version and query. Planner search descriptions,
including fields and the continuation tool, fell from 258 to 112 words.
Replay preserved all 1,116 previews and reading locations. All 185 available
continuations resolved to the original next page parameters.

Compared 23 complete requests with the previous build using the hour and
Louvre archives and local previews. Fourteen changed only tool declarations,
eight stayed identical and the fact preview also gained the citation rule.
The opening planner request still differs from `dcb9c71b` only in tools and
run metadata. Offline tests covered both provider formats, factual rechecks,
a restart with a real PostgreSQL index and pagination of 100 grouped
originals. This check used no model calls, prompt overrides or manual edits.

### First plan with reading links, 20 December

Run `b714dd8b` at `0e3b0ca3` used the same hour brief, Gemini packet and
model profiles as `dcb9c71b`. A clean store excluded prior follow-ups.
Only tool declarations and identifiers changed in the submitted opening
request. The production `plan` stage completed, including its first notes
save. The earlier refusal did not recur. Its cause remains unknown.

Of 39 source reads, 23 opened a document, 12 followed search hits and
four followed adjacent pages. All 12 hits came from earlier turns and
their previews appeared in the returned text. No invalid links. Two
documents (S29 and S50) contained only access challenges. The opening
Moche example came from a search for Kinsey survey data that matched an
image credit. Useful navigation and relevance are separate questions.

Compare the **first** plan of `d0e04218` before review. This time the
planner followed a hit in S47 to Cahill's comparison of two illustrations
of the same scene. China gained five minutes. The two closing US acts
still take 16 minutes, down from 17. Lewinsky's own accounts from 2014
and 2018 now close the story. Rome still allocates three of five beats
to one Catullus poem. Nine acts total 55–64 minutes on paper.

The 17 model calls cost $0.893245 and three Exa Low reports cost $0.085.
The earlier first plan cost $1.242025 including four reports. The planner
instructions and context accounting also differed from that completed
run. One comparison cannot establish a cost improvement.

No prompt overrides, manual edits or downstream stages. The local runner
attempted to mark a pause after the first plan. That marker requires
editorial clearance. Exporting the completed journal entry reproduced
the model output after resolving section references. For first-plan-only
runs export that entry directly and leave clearance unset.

## Missing findings

The original Exa, Gemini and Valyu comparisons overstated the success of follow-ups. The retrieval step returned useful information, but the next stage required verbatim matches even for open questions. Some reports reached the planner with only a title or unresolved leads. In those cases a subsequent query could look like independent discovery even when the lead came from research.

Replaying 16 saved Exa Low responses exposed 15 of 29 findings before the fix and all 29 after it. Open questions now deliver a synthesis with links. Exact support remains necessary for a request to verify quoted words. Exa Contents obtains text from selected URLs separately from asking a question. A lead still needs a retrievable source before it can support a claim.

For any new comparison record the initial dossier, eligible document set, follow-up receipts, delivered findings, sources opened, selected reports and the reviewer’s rationale. Sharing immutable retrieval work does not confer membership in another run's document set.

## Search

* All 113 audited requests offering search across three planning experiments had lost the cross-language explanation and shared-text warning. Production restored the descriptions on one hybrid `search_sources` tool. Separate question and exact-string tools ran in a three-turn trial on 14 December. The planner tried both but opened no search hit before ordering research. The trial produced no plan. See the [later keyword lookup](#separate-keyword-lookup-23-december).
* Searching documents and commissioning research are distinct operations. The [two-host recording comparison](editorial.md#which-recording-used-which-settings) identifies exactly which drafts exposed document tools. None of the teller variants could commission research.
* On 14 December, routing short queries to the word matcher lost six known passages and gained one. Hits fell from 32 to 27 on 43 formulations of 16 targets (`1a304ad4`, six links, 2,400 characters per read). The separate live choice trial used contiguous strings (`8f8a4d83`). Neither change shipped.
* Showing the whole ranked window shipped in `76ac9edb`. Visible targets rose from 15 to 27 on those 43 formulations. Across 59 queries, opening all six links for 9,600 characters still reached 48 targets before and after. Replacing positions with reading links on 20 December preserved the ranked hits. None of those measures establishes which evidence a reviewer actually used.
* The cloud comparison mixed full documents with a preselected passage pool. In the reranking audit, 22 of 160 positions were outside the corresponding original candidate lists. Some alternative passages contained equivalent answers. Those results do not justify replacing the local search stack with Voyage or OpenAI.
* Reconstructed searches reproduced all 61 saved result pages across cable, Pisa and the cross-cultural episode. None of the 29 questions in the last case searched the whole library. The agent was checking sections it had already selected. A provider cannot recover documents excluded by the scope of the query.

Use the [offline benchmark](../operator/source-search/README.md) to measure candidate retrieval. Evaluate discovery separately with actual agent questions, eligible documents, offsets, previews, opened text and subsequent decisions. A preview can omit evidence present in the source.

### Madras windows in the ice dialogue, 23 December

In `d0066840` the fact checker read all of M8 before searching. The final
citation covered multiple claims and seven available documents including
S18. The tool could scope to one source, all 17 sources of M8 or the full
corpus. All three searches used all 64 documents. The checker read S58,
reopened it and requested the cut in F23. In `7c9eda5e`, the correct passage
surfaced via a different query about the Bengal company and demolition.

Rank of the passage describing windows and verandahs, with six hits per page.
The first column of ranks is archived. The others use the same local index,
models and original queries, reranked separately for each scope. The
seven-document scope was supplied offline. S18 alone uses hindsight.

| Search | All | M8 | Paragraph citations | S18 |
| --- | ---: | ---: | ---: | ---: |
| E21 | 64 | 38 | 19 | 1 |
| E48 | 58 | 28 | 20 | 1 |
| E53 | 18 | 16 | 15 | 1 |

E53 reproduced its original first six hits. The query included quoted
windows and verandah. The lexical branch treats words as alternatives.
The final ranking favored other passages about the building. The two terms
together matched a single passage in M8 using English full-text search,
the one in S18. Giving the hybrid ranker only those two words put it 30th
in M8. That diagnostic chose the terms manually and does not establish that
the agent will pick them. Scope alone did not resolve this case.

**Recheck against the December 14 alternatives.** The old word matcher
also missed S18 in the first six for all three unchanged queries, even
within the seven citations. Requiring all quoted phrases in one indexed
passage with the stored language dictionaries yielded zero matches for
7 of the 14 quoted searches across the two ice fact reviews. E48 also
quoted Madras and E53 quoted Kernan. The passage says Chennai. Do not
infer that enforcing quotes would have recovered it.

The original planner and plan revision had both opened text containing
the sentence, without citing it for the windows. For each unchanged query
we tested the last M8 citation group offline, searching each original
independently and taking its first preview. S18 showed the sentence all
three times. That used seven separate searches and seven previews per
query. It tests one hand-selected group and one fact. It does not test
whether the checker will choose the group or act on the result.

Keep global ranking. Consider checking the cited documents separately
when the first search misses a reported detail. Do not replace the main
page with one result per document. Of ten targets in the earlier agent
audit (`796ce1ab`), eight appeared in the planner's first six windows
but only four were the highest ranked window of their own source. That
comparison filters saved ranks without rescoring. No generation, manual
script edits or product changes.

**What the reranker received.** Both ice reviews used the same tool
description, which asks for a focused question and permits names, numbers
or phrases for wording. All 23 and 28 searches respectively used lists of
terms. The same string drives every retrieval branch and each passage
comparison. The reviewer’s script and reason for searching stay outside
the reranker.

In E53 only the lexical branch supplied the target (64th). It ranked
122nd after fusion and 18th after reranking. Replaying the original query
on the frozen 183 candidates reproduced every score and rank. Three manual
questions then changed only the reranker input. A separate local replay
used each question for the full search over the same 64 documents.

| Question | Frozen 183 | Full search |
| --- | ---: | ---: |
| Did Biligiri add windows and a verandah when he converted the ice house into Castle Kernan? | 11 | 12 |
| What changes were made to the ice house in Madras when it became a private residence? | 46 | Absent from candidates |
| Did the ice house in Madras get windows and verandahs when it was converted into a home? | 13 | 11 |

None reached the first six. These probes test phrasing on one passage.
They do not measure how a different tool description affects agent choices.

### Whole-library searches, 23 December

Compared 85 distinct archived queries against their own admitted texts.
The two ice fact checks above contributed 39, cable planning and review
eight, and the Louvre 16 plus a separate selection of 22 from 182 saved
queries. Chose references by hand before scoring each set. A hit requires
a full ranked window containing a marked phrase in its original document.
Several queries can target the same fact. Other sources can answer it too.

| Queries with a reference hit | Ice | Cable | Louvre | Extra Louvre | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Archived first six | 23 | 3 | 7 | 17 | 50 |
| Six BM25 results | 22 | 3 | 11 | 15 | 51 |
| First four plus two BM25 results | 27 | 3 | 8 | 16 | 54 |
| First six plus up to two BM25 results containing missing terms | 29 | 3 | 8 | 17 | 57 |

Used SQLite FTS5 with Porter stemming on the same window boundaries.
The last probe required a match for a query word absent from the six
texts and scored by the full query. No preferred sources or past reads.
On ice, the candidate pool contained a reference for 36 of 39 queries.
The first six hit 13 before reranking and 23 after it. Replacing two
slots displaced eight of 39 links followed from global searches, four
cited in findings, including the inscription on the cup.

The last probe added 128 windows. Three of seven gains concerned the
same windows in Madras, two passages had already been read, and two
queries already surfaced other accounts. Conversely, none of 190
Louvre candidates mentioned Modane. The supplement found the handover
in S75, outside the marked S17 and S48. Of the three manual questions
above, it recovered the two naming windows. The broad one still missed.

Retain global retrieval and its first page. Evaluate a separate lookup
for a specific missing detail before a cut. No evidence yet that showing
extra results by default improves editorial decisions. Offline only,
no changes to scripts, prompts or production retrieval.

### Separate keyword lookup, 23 December

New writing runs offer `search_keywords` alongside `search_sources` wherever
passage search was available. Use the former for distinctive source words,
names and numbers. The latter keeps its hybrid ranking for questions.
The fact checker can try a missing detail before requesting a cut. No
automatic second call, query-length routing or restriction to cited sources.
Both tools use the same authorized index, original-text links and pagination.
BM25 scores matching words independently using PostgreSQL word positions
and frequencies in the requested collection. It skips neural reranking.

Replayed the same 85 queries and marked passages above on PostgreSQL.
Kept the original document sets, tokenizer and window boundaries. Used
stand-in vectors in an isolated database and disabled query inference for
the keyword replay. Compared against the saved hybrid pages. All 510
keyword links opened the matching preview in the original text.

| First six contain a marked passage | Ice | Cable | Louvre | Extra Louvre | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Archived hybrid | 23 | 3 | 7 | 17 | 50 |
| Product keyword search | 22 | 3 | 9 | 15 | 49 |
| Found by either search | 27 | 3 | 10 | 17 | 57 |

Seven extra hits covered five distinct passages. Keywords alone lost
eight hits. In `d0066840`, S18 rose from 58th to sixth for E48 and 18th
to fourth for E53. E21 still missed. A separate replay on the original
index with the real local models reproduced the hybrid E53 page.
The long Louvre train query missed Modane in both lists. A manual
query for `Modane` alone found S17 first, outside the 85 scored queries.

Compared full request previews with `7c9eda5e` planning and `d0066840`
fact review. Only search and reading tool declarations and the fact
review's search instructions changed. No script edits or paid calls.
The union measures availability across two pages. The first live check follows.

### Ice fact check with both searches, 24 December

Ran only the first fact check in `37ee90e2` at `5b1110eb`. Reused the
109-turn script, accepted plan, research and profiles of `d0066840`.
Compared the complete archived first requests. The changes were the search
instructions, tool declarations and run metadata. Kept all acquisition and
research tools available. No manual script edits. The operator tried to
record a planning pause after the completed reading on a fixed plan.
Corrected the operator stop status and verified the saved output hash
against the export without another model call.

| First reading | 23 Dec | 24 Dec |
| --- | ---: | ---: |
| Hybrid searches across all documents / scoped | 20 / 8 | 13 / 1 |
| Keyword searches across all documents / scoped | 0 / 0 | 0 / 15 |
| Original passages opened | 30 | 19 |
| Claim decisions / required findings | 34 / 23 | 24 / 18 |
| Model turns / web searches | 8 / 1 | 7 / 1 |
| Cost from receipts at pinned rates, USD | 0.364664 | 0.311120 |

The checker sent term lists to hybrid search again. It used keywords
inside S49 twelve times, S21, S22 and S33 once each. Six keyword searches
led directly to reads. Four of those passages were cited across nine
findings. E25 led to the ticket theft account in S49. F10 correctly
distinguished theft from repeat redemption, missed in the earlier check.
Both checks had opened that passage. Causality remains uncertain.

The lower finding count includes combined objections and missed checks.
The checker noted uncertainty about the Madras conversion without asking
for a cut. D24 verified the building's later use. The checker never opened
S18 or S4. E49 mixed names, dates and architectural details in one global
query. Offline BM25 on that same query ranked the passage 67th. Manual
`windows veranda` missed the global shortlist but ranked third within M8.
`windows verandah` ranked fourth globally. In Bombay the first E15 hit
was S48, cited in M10 for the 1862 factory. The preview started after
that fact. Opening the link would have shown it. The checker opened S49
instead and omitted the earlier factory objection.

Keep keyword lookup for specific details. This run shows no use of it
across the whole library and no reliable improvement in factual coverage.
Distinguish failure to retrieve a passage from failure to open an available
source when comparing subsequent readings.

**Query wording in the same run.** All seven requests kept the same
instructions and declarations. Both tools took `query` and `within`.
The checker sent term lists in all 14 hybrid calls despite the field
asking for one focused question. The planner trial in `8f8a4d83` used
`search_by_meaning(question, within, …)` with explicit full-sentence
guidance and got three questions. It also changed the other tool and
used a different model and role. That result cannot isolate a field name.

Offline replay over the same 64 documents with the production hybrid
ranker. Before replay, chose one reference detail per query and wrote
two English probes per detail. Ranks are for a window containing the
marked passage. A dash means outside the ranked list.

| Call and reference | Archived | Focused terms | Focused question |
| --- | ---: | ---: | ---: |
| E10 bishop's last ice, S6 | 1 | – | 1 |
| E11 salt in the dessert mixture, S21 | 28 | 1 | 3 |
| E12 cup donor, S33 | 5 | 2 | 3 |
| E13 stolen tickets, S49 | 13 | 1 | 1 |
| E14 ice for hospitals, S49 | 141 | 4 | 6 |
| E15 Indian signatories, S49 | 4 | 1 | 1 |
| E17 ice-cutting patent, S49 | 11 | 3 | 1 |
| E49 conversion windows, S18 | – | – | 15 |

First-six hits rose from 3 to 6 and 7. On E17, narrowing the original
list about coffee debt, patents, profit and competition to `Wyeth ice
cutting patent` already recovered the target. The question was “Did
Wyeth patent his ice cutting technology?” The probes changed both
wording and specificity. They measure retrieval on selected details,
not automated coverage, punctuation or the effect of a new prompt.
No paid calls, product changes or edits to the episode.

**Search descriptions, 24 December.** The product now labels the tools
“Semantic search.” and “Keyword search.” Query descriptions give only
the hard limits. Removed the suggested fallback order and duplicate
navigation advice. Retrieval and scope are unchanged.

Compared complete offline requests before and after on the ice fact
check (`37ee90e2`) and plan (`7c9eda5e`). Only instructions and tool
descriptions changed. The pre-change fact request matched the live
archive. The archived plan predates the two-tool setup. No overrides,
manual edits or new generation. Whether the model chooses differently
remains untested.

### Ice fact check with minimal search labels, 24 December

Ran only the first factual reading in `feb2568e` at `3325bcb9`. Reused
the command from `37ee90e2` with a new run ID. The 109 turns, materials,
retrieval configuration and model settings matched. Compared the complete
first requests. Only instructions, tool descriptions and metadata changed.
No manual edits, acquisition restrictions or provider overrides. The operator
stopped after the validated review. The model recommended revision.

| Measure | d0066840 | 37ee90e2 | feb2568e |
| --- | ---: | ---: | ---: |
| Hybrid searches, library / scoped | 20 / 8 | 13 / 1 | 14 / 1 |
| Keyword searches, library / scoped | — | 0 / 15 | 0 / 13 |
| Source reads / exact repeats | 30 / 8 | 19 / 2 | 39 / 11 |
| Claim decisions | 34 | 24 | 35 |
| Contradicted or unsupported decisions | 23 | 18 | 20 |
| Required findings | 23 | 18 | 16 |
| Model turns / web searches | 8 / 1 | 7 / 1 | 18 / 1 |
| Cost from receipts at pinned rates, USD | 0.364664 | 0.311120 | 0.464449 |

F5, F6, F11 and F14 each group two adverse decisions. All 15 hybrid
queries used terms or fragments. Seven keyword results and eight hybrid
results led directly to source reads. S18, S4 and S48 were opened by ID
on the second turn, before any search result arrived. The returned passages
included the Madras windows and verandahs and the 1862 Bombay factory.
None was cited in the final claim decisions. D30 and D33 addressed broader
claims. The new label alone cannot explain the change in document access.

F9 recovered the cup donor from the inscription in S33. F15 distinguished
the two Calcutta ice houses using S49 and S55. D21 accepted a narrower
description of Ladd's complaint and missed the script's extra assertion
of repeat redemption, despite citing the passage on stolen tickets.
The adjacent 100 and 80 tons in turns 38–39 still need clarification.
F13 asks for a disclaimer about transport already present in turn 84.
Two provider compactions preceded 11 exact rereads and six history pages.
The checker requested two new sources, obtained S68 and could not open
the biography. No supplemental investigation ran.

### Separate question and keyword fields, 24 December

Across the two ice readings with both tools, the checker used hybrid
search for all 27 library searches and keyword search for 28 of 30
scoped searches. All 29 hybrid calls used fragments. New writing runs
offer `search_by_meaning(question, within)` for one question in a full
sentence and `search_keywords(terms, within)` for words, names or numbers.
Both scopes remain available. This reuses the question interface from
`8f8a4d83` and keeps BM25 for keywords. The earlier trial used literal
phrase matching and stopped after three turns before sending a research
order. Neither the rankers nor the episode text changed here.

Compared full offline requests against `ebbeb42e` on the ice plan
(`7c9eda5e`) and fact check (`feb2568e`). Only the two search declarations
changed. The prior fact request matched the live archive. The archived
plan predates both tools. Passed three archived planner questions and
13 ice keyword calls through validation and dispatch using the new fields
and omitting obsolete pagination arguments. Text and scope were preserved.
No provider calls or overrides. Whether the checker now asks questions
and verifies more claims remains open.

### Ice fact check with question and terms fields, 24 December

Ran the first fact check only in `d6ed8463` at `f9301d97`. Reused the
109-turn dialogue, fixed plan, materials, provider settings and tool
access from `feb2568e`. Compared the archived first requests. Only the
two search declarations and run metadata changed. No manual edits or
restrictions on new material. Stopped after the validated review.

| Measure | feb2568e | d6ed8463 |
| --- | ---: | ---: |
| Hybrid searches, library / scoped | 14 / 1 | 0 / 0 |
| Keyword searches, library / scoped | 0 / 13 | 13 / 7 |
| Reads / distinct documents / exact rereads | 39 / 13 / 11 | 32 / 9 / 7 |
| Claim decisions / adverse decisions / findings | 35 / 20 / 16 | 31 / 20 / 18 |
| Review turns / anchor repairs / web searches | 18 / 0 / 1 | 7 / 1 / 1 |
| Cost from receipts at pinned rates, USD | 0.464449 | 0.340809 |

The checker sent every term list to BM25. It never asked a semantic
question. E48 missed S18 on windows and verandahs. E56 opened that
sentence via a customs search. No decision assessed the renovation.
The automatic repair corrected one quotation reference in D4 and cost
USD 0.001255, included above. It left the verdicts and advice intact.

F5 flagged the unclear 100 tons delivered versus 80 lost. F10 caught
repeat redemption of stolen tickets. Both readings had opened the letter.
Three earlier objections disappeared. D4 checked financial loss on Martinique
without checking weak sales. D13 checked committee membership without
checking Tagore's personal control of supplies. D28 checked the end of
imports without checking which ice house was demolished. The checker
had the committee passage and both sites in S49, but missed S34 on brisk
sales and S55 on demolition. The prior reading reached both via hybrid
search. The queries also differed. This run shows a change in tool use
without establishing better coverage or superiority of either ranker.

### What changed before the first search, 24 December

The first ten tool results delivered to the checker in `feb2568e` and
`d6ed8463` matched exactly. Both search tools were available with automatic
choice in all seven turns of the latter. Its 20 keyword calls came in
two batches of 12 and eight. The first batch preceded all search results
and context compaction. Every page offered six hits and the checker opened
links from 18 of the 20 pages. A full page gives little indication that
the specific question remains open. The 14 December planner's literal
tool could take one contiguous phrase. Today's keyword tool accepts the
same multi-topic lists that previously went to hybrid search.

Local replay on the 64 admitted documents of `d6ed8463`. Reused the
saved index and product rankers. Selected five details from the review
comparison. Each cell gives the rank of the window containing the marked
passage in BM25 / hybrid order. Only the first six are initially visible.
A dash means outside the ranked set. All five original BM25 pages matched
the archived window positions. The questions were written manually.

| Search and passage | Original terms | Focused question | Question used in replay |
| --- | --- | --- | --- |
| E20 demolition, S55 | 46 / 8 | 5 / 2 | Was the Calcutta ice house demolished in 1882 the same building erected by public subscription in 1835? |
| E21 sales, S34 | 30 / 4 | 18 / 3 | How well did the first shipment of ice sell in Martinique in 1806? |
| E18 committee, S49 | 2 / 7 | 1 / 4 | Did Dwarkanath Tagore personally distribute ice in Calcutta or was he a member of the supply committee? |
| E48 renovation, S18 | 11 / – | 69 / 16 | What happened to the windows and verandas when the Madras ice house was converted to a home? |
| E14 tickets, S49 | 5 / 5 | 5 / – | Did Ladd report that stolen tickets were used a second time to obtain ice? |

The fourth hybrid link on the ticket question still opened a longer
passage containing the evidence. Shorter terms alone also changed ranks.
For example, `Calcutta ice house demolition 1882` gave 7 / 4 and
`Ladd tickets theft` gave 2 / 1. These selected cases measure access to
specific evidence. They cannot identify a winning query format.

The final request still contained the two ice houses (E50), committee
membership (E51) and circular verandahs (E56) after compaction. The
checker marked all 109 turns reviewed. D13 covered committee membership
in turns 46–51 and omitted personal distribution in 51. In the prior
reading D16 and D17 separately assessed these claims. Compare the actual
claims against the decisions before attributing missed findings to ranking.
No provider calls, changes to the script or production changes in this replay.

### A known interview in the Louvre revision, 20 December

In `2fe5dd51` the planner searched all documents for both the police
interview and storage while opening S60 directly in the same turn. None
of the six hits came from S60. Its opening page ended before Medeiros's
answer. The [recheck](editorial.md#general-recheck-of-the-revised-louvre-plan-20-december)
never opened that interview.

Replayed the planner's exact query locally on the same corpus and hybrid
index at `f63d74f0`, changing only the scope to S60. The first preview
missed the answer, but following its link returned both the table and
the later crate. A separate question about storage in Russian gave the
same first-link result within S60 and missed S60 in the first six hits
across all documents. This tests retrieval, not the model's next action.
No paid calls, prompt changes or manual edits to the plan.

### Checking disputed claims during plan revision, 20 December

Keep the source check shared by the first planner and the revising
planner. Only the first explores alternative stories. The revision asks
the planner to search disputed claims separately, scope a search to a
known document and use the returned passage to resolve conflicting notes.

Run `13485d5d` repeated only `plan-revise` on the same Louvre plan,
reviews and materials as `2fe5dd51`, including X1. Both used the same
projection of `de1b376d` without obsolete host fields. Only the revision
instructions and identifiers changed in the submitted request. The initial
planning prompt was unchanged. No overrides, manual edits, new research
or acceptance reading.

The planner opened the first S60 match, retained the attributed sequence
as a short bridge, and corrected absence to lateness using S3. The fourth
act went from 3:45 to 2:30 at the midpoint. The previous revision cut the
sequence and took 2:20. All 12 document reads followed search hits,
up from 8 of 14. Searches rose from 7 to 18. Some queries still mixed
claims. Six GPT-6.1 Sol calls in each run cost $0.300800 versus $0.254922
previously. Elapsed time rose from 3:49 to 4:33. This single comparison
checks one disputed passage. Reliability across topics remains open.
