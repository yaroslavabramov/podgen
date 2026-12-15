# Recorded evaluation results

## Comparing plans for dialogue episodes

[Product verification for the 15 December episode](2026-12-15-product-parity.md). The local composer now offers room for four follow-ups after Gemini for new episodes of at least an hour. All 138 speaker and text pairs matched the listening cut before synthesis. No paid rerun.

[Dialogue on the 15 December plan](2026-12-15-early-dialogue.md). Both readings cleared the second revision. The 7,775 words project to 51:50 at the estimated host rate. Includes act budgets, the remaining repetitions in Rome and the shortened ending.

[Duration check on the second reading, 15 December](2026-12-15-review-density.md). The same revised plan passed with zero findings when the first reading’s scene and timing instructions were included. The editor addressed the longer opening acts together.

[Hour with early Exa requests, 15 December](2026-12-15-early-hour.md). The editor cleared 56:45. Ibadan brought back participants’ motives, China dropped out, and eight chapters remained. The saved-dossier run used four Exa jobs. At the time, local app presets allowed only one after Gemini, so the second request would stop a full episode.

[Reference for the hour on attitudes across cultures](2026-12-14-search-retest.md). The accepted 58:30 Gemini repeat included a separate chapter on participants’ own experiences, supported by a Canadian survey. Compare what the listener learns from the extra perspective. Neither the chapter count nor the specific survey is required.

The [initial planner](../../backend/src/podgen/writing/prompts/current/planner.md) can again request independent research directly after reading the report. The first request on the same assignment matches the reference in model, input and research tool, and retains the newer local search. Both [intervening](2026-12-14-product-hour.md) [runs](2026-12-14-discovery-hour.md) reproduced their archived requests apart from metadata. Offline tests verified early dispatch and receipt with a simulated Exa provider.

[Full hour after the search change, 14 December](2026-12-14-discovery-hour.md). The planner read and rejected the Tahiti passage. It kept the same eight chapters in order, with no Exa follow-up. The second review confirmed all five requested changes and rejected two unsupported claims about the letter writer. No plan was accepted.

[Testing alternatives before choosing stories](2026-12-14-discovery/README.md). New research plans investigate an alternative first. The streaming search page shows ranked windows. Three independent decision probes cover the first search, reading the Tahiti passage and requesting follow-up research. Those probes stopped before drafting.

[One hour on the retained Gemini dossier, 14 December](2026-12-14-product-hour.md). The planner searched across documents first. A South African ruling replaced Clinton inside the legal chapter. The same eight chapters stayed in order and the survey of participants disappeared. The editor cleared 57 min 30 s. A trace audit identified a Tahiti lead in the fifth search result and traced why the planner skipped further research.

[Production story selection, 14 December](2026-12-14-topic-audit/README.md#selection). New episodes use the [Gemini brief](../../backend/src/podgen/episodes/production/dossier-v2.md) from the broad investigation and the [planner](../../backend/src/podgen/writing/prompts/current/planner.md) checks retained sources before focused Exa questions. It compares alternatives before assigning time. The [separate shortlist](2026-12-06-two-step-hour-plan.md) stayed out. Earlier experiments below used different combinations. Fresh and archived requests were verified offline.

[Where subject selection narrows](2026-12-14-topic-audit/README.md). Ten draft-to-acceptance histories, six dossiers and two earlier duration controls. Traces distinguish material missing from a report, available but unseen evidence, and deliberate exclusions. Includes an offline comparison with the local application presets.

[Actual planner and reviewer searches](2026-12-14-agent-search/README.md). Matched 61 searches to tool responses in three episodes. Replayed 38 verbatim queries on the available corpus. The hour-long draft and its first review never searched across the whole library.

[OpenAI, Gemini and Voyage retrieval](2026-12-14-cloud-retrieval/README.md). Full-corpus tests cover OpenAI and Gemini. Voyage was rate-limited to a smaller pool. The reranker test inserted the target in every shortlist. The follow-up audit found alternative sources and a tie at six results on these shortlists.

[Retrieval across 88 documents](2026-12-14-retrieval-review/README.md). Tested eight facts in two languages, compared BM25 and E5, and isolated how exclusions, reranking and short previews affect the evidence shown to the planner.

[Why candidate 239 ranked first](2026-12-14-ranking-diagnosis/README.md). Two incidental terms admitted corrupted OCR. Removing stray spaces reduced its score 79-fold. A 32-candidate cap still gave the book both top spots.

[Live planner choice between question and literal search](2026-12-14-search-choice/README.md). The planner asked three complete questions, ran two literal lookups and opened 14 documents from the start. It requested research before opening any returned hit. Stopped before Exa dispatch.

[Separate word and meaning search](2026-12-14-search-split/README.md). Routing keyword queries to the existing text search reduced first-page passage recovery from 32 to 27 of 43. Adding a second hybrid page reached 34. The replay covers eight more planner searches, including a name lookup that helped locate a mention but did not answer the question.

[Planner search before follow-up research](2026-12-14-planner-search.md). Two live turns on saved Gemini material. Six local searches led to five document reads and two refined searches. The planner used keywords and did not order research in those turns. No plan generated.

[Production Exa integration](2026-12-14-exa-production.md). New episodes use Gemini for the dossier, Exa Low for open follow-ups and Contents for both sets of links. Script checks remain on Terra. Earlier comparisons below describe the versions used on their run dates.

[Follow-up synthesis replay](2026-12-14-followup-synthesis.md). The production report reader delivered all 29 summaries and URLs across 16 archived Exa answers, up from 15. Script checks still require matching source passages. No live model ran.

[Follow-up delivery audit](2026-12-14-followup-integrity/README.md). All 16 Exa Low orders returned `resolved`. The planner read four reports with leads alone and two containing only its own question. Plan acceptance does not establish follow-up quality. Check the delivered text of each order before drawing conclusions about the researcher.

[Which planner ran and where the Canadian study came from](2026-12-14-planner-provenance.md). All four December 14 hour-plan runs used the same separate planner snapshot with Exa Low follow-ups. The main backend has a different planning instruction and follow-up provider.

[Historical source search audit](2026-12-14-search-audit.md) reproduced the original 12/13 result. Both profiles reached the same 20 of 30 additional targets after opening results. The [local benchmark](../operator/source-search/README.md) measures preview, ranked passage and proposed read separately.

[Gemini hour-plan search retest](2026-12-14-search-retest.md) recovered the missed passage before review. All 16 initial searches still used keywords. A local replay traced an earlier miss to reranking past the six visible hits.

[Research tool audit](2026-12-14-research-tools.md) found the same missing search instructions in all three hour-plan comparisons. New runs pin the corrected declarations. Historical requests retain their original wording.

[Valyu Standard alongside Gemini and Exa Medium](2026-12-14-valyu-focus/README.md) produced a 59:30 plan for $1.93 in 25 minutes. Two Exa follow-ups made the Japanese chapter possible. US-centred chapters took 18 minutes. The plan passed the standard review cycle.

[Gemini and Exa Medium on the same cross-cultural question](2026-12-14-gemini-focus/README.md) compares two hour-long plans with Exa Low follow-ups. Gemini added China and a medical dispute, passed the standard review cycle and took much longer. Exa brought in interviews from Ibadan. Both needed help with Peru.

[One hour on attitudes across cultures and eras](2026-12-14-focus/README.md) gave US history 11 of 58 minutes, down from 24:30 of 59. The new Exa dossier supplied the broader range. All four follow-ups concerned Peru or the US. Acceptance required an extra revision.

[Contents on two saved dossiers](2026-12-14-contents/README.md) found 109 of 229 Valyu excerpts via Exa versus 83 with the existing loader. Exa returned text at all 25 of its own URLs, including some metadata-only results. Valyu Contents declined the first batch for insufficient credits.

[Exa for five planner follow-ups](2026-12-14-exa-line/README.md) compares Low and Medium with the short in-house researcher. Low plus Contents recovered the missing journal article and matched 15 of 18 quotes for $0.139. Only five matched with the usual page loader. The resulting plans have yet to be tested.

[Short follow-up searches before allocating minutes](2026-12-13-explore/README.md) gave India and Peru 13:30 instead of 5:00 on the same Exa dossier. US-centred chapters still took about 24 minutes. Supplemental searches cost $0.77 instead of $2.69. Both plans required an extra revision.

[Where the scope of a history episode gets decided](2026-12-13-scope/README.md) tracks five recurring subjects in 11 first drafts. In the three latest hour plans the first follow-up investigation supplied the longest act before any review. The audit distinguishes user intent, source access, story selection and the subsequent redistribution of time.

[Two hour-long plans from Exa Medium and Valyu Standard](2026-12-13-geography/README.md) compares geographic range after the planner commissioned its own follow-ups. Exa gained a 13:30 Soviet and Russian chapter plus a Peruvian example. Valyu devoted 41 of 58 minutes to US-centred chapters. Exa required an additional operator-assisted revision.

[Valyu Standard and Exa Medium on the Atlantic cable and John Snow](2026-12-13-exa-valyu-pair/README.md) uses the same detailed instructions on two more topics. Valyu found additional cases in Soho and evidence on cotton trade. Exa explained the 1866 cable tangle better. Both misplaced events in the cable chronology.

[Exa High versus Medium on the same long request](2026-12-13-exa-high/README.md) changes only the effort setting. High added primary texts, a Pompeian inscription and a film seizure case, but dropped Peru and the Sambia study. Medium remains the better value for geographic breadth in this pair.

[Repeating the three-provider comparison with detailed instructions](2026-12-13-research-long/README.md) brought distinct new material on Peru and Japan from Exa and a specific Ming novel from Gemini. All three found the same Sambia study. Valyu kept both film leads but lost several stories from its first long run.

[Valyu Standard, Gemini and Exa Medium on one short brief](2026-12-13-research-short/README.md) compares three full research reports. Valyu followed the JAMA dispute, Gemini traced the actor's trial and Exa compared two generations. None developed an East Asian case. The previous Valyu report had more independent stories for a longer episode.

[Exa Medium and Valyu Standard vs Heavy](2026-12-13-breadth-depth/README.md) compares three research reports on the same open historical question. Standard developed more independent stories, Heavy caught conflicting translations, and none developed a specific East Asian case. No planning or recording ran.

[Tavily Research Pro versus Gemini Deep Research](2026-12-13-research-providers/README.md) compares the same 45-minute research assignment. Tavily added a dispute in Jewish law and a better Kinsey lead, but both reports missed East Asia and Peru. This was a research-only trial.

[Letting Gemini choose its research strategy](2026-12-13-research-strategy/README.md) yielded the same broad chronology and dropped the East Asian material, the film and the JAMA story. The new case on medieval Rus' was nested below the initial table of contents. This trial stopped at the research report. The prompt remains experimental.

[Exploring gaps before choosing acts](2026-12-13-open-selection/README.md) gave the 59:30 plan a new 14-minute story about community responses to AIDS. Medicine and Kinsey fell from 19:30 to 7:00. The geographic range stayed the same. Only the first planning request with research changed. The full supplemental report reached the accepted plan's author materials.

In the [30 vs 60 minute comparison](2026-12-13-length-pair/README.md), both plans used the same seven research sections for the main chapters. Medicine and Kinsey accounted for 14 of the 30 additional minutes. The previously approved hour plan matched the current planning instructions and passed the approval checks again without another generation.

With [story-planning/1](../../backend/src/podgen/writing/story_planning.py) the planner and general plan reviewer see a solo assignment with one `Narrator`. The separate qualifications reader receives the plan and output language. The show can still have two hosts. Their characters enter at [recording](../../docs/podcast-production/dialogue-recording.md). The [hour-long scene plan](2026-12-12-long-form-review.md) served several dialogue runs. Check the saved planning request and its independent reviews before replaying paid work.

## Dialogue generation audit, 13 December 2026

[Production settings and experimental variants](2026-12-13-generation-audit/README.md) · [Matched requests, plan decisions and dialogue examples](2026-12-13-generation-audit/evidence.md). Covers the cable, John Snow, Pisa and the hour-long history episode. The audit reused recorded requests and responses.

[Dialogue repetition review and decision](2026-12-13-dialogue-echo/README.md). The reviewed passages were acceptable despite Anna's tendency to restate Pavel's points. The separate review remains experimental.

## Laying the Atlantic telegraph cable

Could the writing pipeline tell a 30–33 minute documentary from a retained research corpus? The planner and its editor ran on the same materials in two trials. The first trial stopped during the initial factual reading after reaching the cumulative input-token limit. The second allowed a model to request several independent source reads in a single turn and used a USD budget.

| Measure | First trial | Second trial |
| --- | ---: | ---: |
| Model turns for planning and plan review | 103 | 24 |
| Input tokens for those stages | 2,874,346 | 851,246 |
| Writing outcome | Stopped during the first fact-check | Both reviewers accepted the first revision |

In the completed trial the factual reviewer found an attribution error: the draft gave the person who redesigned the cable-paying machinery credit for inventing its self-releasing brake. The revised script separated the two contributions. The listener's review removed several explanations that repeated actions the listener had just heard.

The complete writing cycle took 52 minutes and 57 generations. Of its 2,552,231 input tokens, 1,769,850 were cached. The ledger recorded $2.391449 for writing and review at the rates pinned to that run. The trial reused earlier research and stopped after writing. Its final 3,887 words were estimated at 28:41 for the chosen voice, below the 30-minute minimum. The reviewers accepted the script despite that estimate. There is no measured audio duration for this version.

In the opening scene, the *Niagara* is paying out cable from its stern. Here is the next paragraph in English translation:

> Men stand by the machinery, watching that the rope runs out neither too fast nor too slowly. Electricians sit nearby with their instruments in front of them. They send a current down the rope and wait for an answer from shore. The rope is a telegraph line. They mean to lay it across the Atlantic Ocean.

[Final Russian script](2026-11-23-atlantic-cost-budget/final.md) · [Token and cost ledger](2026-11-23-atlantic-cost-budget/accounting.json)

## The cable episode from topic to accepted audio

The same topic went on to synthesis, recognition of the whole master, automatic re-synthesis of a part with inserted foreign text and two local replacements the user confirmed by ear. The user accepted the 28:33 master. [Report](2026-11-23-atlantic-cable-episode/README.md)

## A recorded two-host conversation

Two host agents recorded the full cable episode as a conversation from the accepted plan and research. A studio clock kept the length within 5% of the plan's budget, and the production fact-check found twelve errors that the targeted revision fixed. [Report](2026-11-24-dialogue-recording/README.md) · [Design](../../docs/podcast-production/dialogue-recording.md)

## From script to audio

An earlier, shorter Russian episode on Egyptian hieroglyphs completed research, writing and synthesis. The exported assembly contained 35,122,560 audio frames at 48 kHz, or 12:11.72. The assembly verified full script coverage. An acoustic review is a separate production decision.

The [Apollo 13 and rain–soil evaluations](2026-11-12-two-topic-cycles/README.md) retain the exact final decisions used by the shared audio fixtures. The adjacent Snow review records serve the same purpose.

## Reproducing historical work

Current cases and operator tools live in [the evaluations directory](../README.md). The development snapshot at `6b668a7c` contains the full collection of dated experiments, intermediate scripts and run notes. In a clone containing that history, use `git ls-tree --name-only 6b668a7c:evals/reports` to list them and `git show 6b668a7c:evals/reports/<experiment>/README.md` to inspect a report. Write new raw exports and provider responses under the ignored `tmp/` directory.
