# Two-host conversation: what was tried and what worked

**Outcome: a full 30-minute Atlantic cable episode recorded as a conversation between two host agents, working from the accepted plan and research without a prepared narrative or a speech sample, then put through the production reading cycle, was judged "quite listenable" by the user.** The production fact-check found twelve factual errors in the recording; the targeted revision fixed them and both rereadings returned `keep`. The resulting design is specified in [recorded conversation](../../../docs/podcast-production/dialogue-recording.md). Nothing is integrated into the episode pipeline yet.

All runs used temporary scripts under `tmp/dialogue-*` (not in the repository). Audio: `tmp/dialogue-long/voice-before.mp3` (30:06, before the first listener revision) and `voice-after.mp3` (29:05). Final script after the production cycle: `tmp/dialogue-factcheck/export/final.txt`.

## Recording

Two separate Claude Opus agents speak in turns.

- **Pavel** prepared the story. He receives the plan without its `promises_opened/addressed` fields, the research notes and a studio clock, and speaks a few paragraphs ahead. The program releases them one at a time.
- **Anna** hears the story for the first time. She sees the conversation so far and after each paragraph either speaks or stays silent. If she stays silent, the next prepared paragraph plays without a new request; if she speaks, the remainder is discarded and Pavel continues from her words.
- Their instructions describe the show and the people rather than rules of turn length or frequency. The captured early versions are [pavel-system.md](pavel-system.md) and [anna-system.md](anna-system.md).
- Synthesis: Gemini `gemini-3.8-flash-tts`, voices `ru-ru-concierge-1` and `ru-ru-podcaster-1`, parts split at whole utterances.

**Length.** Before each turn Pavel sees the budget of the current act (midpoint of the plan's seconds × 2.5 words per second, the rate measured on five voiced conversations of this voice pair), how much has been said in the act and in the episode, and the budgets ahead. Without the clock he inflated acts 1.5–3 times; with it the episode came to 4,505 words against 4,270 (+5%), ordinary acts within ±10%. The first act is too tight for its content for the solo writer as well; that is a property of the plan.

## Production reading cycle on the recording

The recording was imported as the initial script of a writing run (`96b29672`) on dialogue materials that reuse the episode's research and accepted plan. This required accepting a plan and admitted sources across formats when only the format and hosts differ (`391fd110`).

| Reading | Findings |
|---|---|
| Listener | 6: Anna opens seven turns with "подожди"; a repeated telegraph joke; a redundant turn; an inaccurate explanation of the worsening signal; a restatement after the Valentia reply; a repeated ending about the price of a telegram |
| Fact-check | 12: route length confused with cable quantity (1,696 nautical miles between stations); the "live eels" comparison attributed to Henry Field instead of the Illustrated London News; the directors' message attributed to the Queen; Whitehouse's dismissal placed after the September failure instead of 20 August; the 1865 recovery described as nearly reaching the surface instead of about a mile off the bottom; and smaller points |
| Revision | 27 targeted edits; "подожди/погоди" 6 → 0; length 4,496 → 4,513 words |
| Rereadings | listener `keep`, fact-check `keep` |

The cycle cost $1.40. The fact-check took 54 minutes, mostly in local source search: reranking ran on one CPU thread. With all cores a new query takes about 5 seconds instead of 15 (`b756fe52`).

## What did not work

| Attempt | Result |
|---|---|
| One writer composes the dialogue directly | A lecture with hand-over questions and praise in every answer. |
| One writer turns a prepared narrative into dialogue | Compact, but the second host asks no real questions and anticipates the story. |
| Agents with behaviour rules ("she cares about people", a biography, "speak briefly", "bring something of your own") | Every rule was executed in every turn and became a tic. |
| Anna without a knowledge boundary | She brought specialist facts of her own. |
| Pavel without research notes | He answered real questions with "I have not checked". |
| A prepared narrative before recording | On half an episode no audible gain over working from the plan; it costs a separate writing cycle and lengthens the conversation. |
| A speech sample of another podcast | Same echoes and "подожди" with, without and with a different sample; dropped, which also removes the rights question. |
| A hosted reranker (Jina) for source search | The key hit its tokens-per-minute limit after four queries (429); not pursued. |

## Lessons

- Recurring manners (an opening word, echoing the other speaker, confirming before answering, deferring answers) are not visible in a single turn. The listener finds them when told to compare how each speaker begins and ends turns across the whole conversation (`listener-dialogue.md`); the targeted revision removes them without making speech written.
- The plan, not the format, defines the story. A plan accepted for a solo episode can be retold by two hosts.
- The fact-check is essential: a confident host answering from research makes mistakes a listener cannot hear.

## Not verified

- One topic, one voice pair, Russian, about thirty minutes.
- Anna speaks in almost every pause; acceptable by ear, not measured.
- The revised final script has not been voiced.
