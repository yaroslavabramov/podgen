# Evaluation decisions

Start with the question you are testing. Each record separates the production decision, its evidence and what remains uncertain.

These are dated records. Code paths and tests they mention may have been removed since; the conclusions describe what was measured then.

| Question | Record |
| --- | --- |
| Which source reached the planner, and what did provider comparisons actually measure? | [Research and search](research.md) |
| Which settings produced the Pisa and hour recordings? What shipped? | [Recording inputs and editing decisions](editorial.md#which-recording-used-which-settings) |
| Why do longer assignments repeat material? Who handles qualifications and revisions? | [Planning, writing and host behaviour](editorial.md) |
| What was exercised through the application? What needed manual repair? | [Operations, recording and listening](operations.md) |
| How did separate API and worker processes handle access, provider limits, load and recovery? | [Hosted qualification](hosted.md) |
| How do I run a comparison today? | [Cases and offline operators](../README.md) |

For dialogue comparisons under [story-planning/1](../../backend/src/podgen/writing/story_planning.py), inspect the complete plan and its separate review. Both use one narrator. Hosts enter during recording. Compare like durations, input sets, language, planner, editor and stage boundaries. An accepted plan, an approved script, a rendered recording and a reviewed master answer different questions.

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

[Opening a dialogue episode, 2 December](editorial.md#two-host-recording). The hosts introduce the show together before taking their usual turns. Includes comparisons with separate introductions and tests on the Wright brothers, GPS and Apollo 13.

Two host agents recorded the full cable episode as a conversation from the accepted plan and research. A studio clock kept the length within 5% of the plan's budget, and the production fact-check found twelve errors that the targeted revision fixed. [Report](2026-11-24-dialogue-recording/README.md) · Design

## From script to audio

An earlier, shorter Russian episode on Egyptian hieroglyphs completed research, writing and synthesis. The exported assembly contained 35,122,560 audio frames at 48 kHz, or 12:11.72. The assembly verified full script coverage. An acoustic review is a separate production decision.

The [Apollo 13 and rain–soil evaluations](2026-11-12-two-topic-cycles/README.md) retain the exact final decisions used by the shared audio fixtures. The adjacent Snow review records serve the same purpose.
