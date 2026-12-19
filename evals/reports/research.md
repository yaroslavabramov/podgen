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

## Missing findings

The original Exa, Gemini and Valyu comparisons overstated the success of follow-ups. The retrieval step returned useful information, but the next stage required verbatim matches even for open questions. Some reports reached the planner with only a title or unresolved leads. In those cases a subsequent query could look like independent discovery even when the lead came from research.

Replaying 16 saved Exa Low responses exposed 15 of 29 findings before the fix and all 29 after it. Open questions now deliver a synthesis with links. Exact support remains necessary for a request to verify quoted words. Exa Contents obtains text from selected URLs separately from asking a question. A lead still needs a retrievable source before it can support a claim.

For any new comparison record the initial dossier, eligible document set, follow-up receipts, delivered findings, sources opened, selected reports and the reviewer’s rationale. Sharing immutable retrieval work does not confer membership in another run's document set.

## Search

* All 113 audited requests offering search across three planning experiments had lost the cross-language explanation and shared-text warning. Production restored the descriptions on one hybrid `search_sources` tool. Separate question and exact-string tools ran in a three-turn trial on 14 December. The planner tried both but opened no search hit before ordering research. The trial produced no plan. Keep the single tool.
* Searching documents and commissioning research are distinct operations. The [two-host recording comparison](editorial.md#which-recording-used-which-settings) identifies exactly which drafts exposed document tools. None of the teller variants could commission research.
* A synthetic search benchmark and an agent trace answer different questions. A split based only on whether a query *looks* like keywords misroutes some searches. The agent used both tools when given their distinct purposes. Inspect filters and offsets before attributing a miss to the embedding model.
* The cloud comparison mixed full documents with a preselected passage pool. In the reranking audit, 22 of 160 positions were outside the corresponding original candidate lists. Some alternative passages contained equivalent answers. Those results do not justify replacing the local search stack with Voyage or OpenAI.
* Reconstructed searches reproduced all 61 saved result pages across cable, Pisa and the cross-cultural episode. None of the 29 questions in the last case searched the whole library. The agent was checking sections it had already selected. A provider cannot recover documents excluded by the scope of the query.

Use the [offline benchmark](../operator/source-search/README.md) to measure candidate retrieval. Evaluate discovery separately with actual agent questions, eligible documents, offsets, previews, opened text and subsequent decisions. A preview can omit evidence present in the source.
