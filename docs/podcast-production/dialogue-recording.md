# Recorded two-host conversation

A dialogue episode is not written by the author. It is recorded as a conversation in which two agents take turns speaking for the show's permanent hosts. The rest of the episode path is shared with solo episodes: a plan with its review, the listener and fact-check readings, targeted revision, rereadings, synthesis, audio verification and acceptance. Evidence and measurements are in the [evaluation report](../../evals/reports/2026-11-24-dialogue-recording/README.md).

## Why record rather than write

A writer who composes both parts at once produces ping-pong: turns alternate by pattern, the second voice restates the first or asks questions it already knows the answers to. Separate agents do not know the other's next turn and respond to what was actually said. A prepared solo narrative as an intermediate stage is unnecessary: on half an episode, recordings from the plan and from a narrative sound equal, while the narrative costs its own writing cycle and lengthens the conversation.

## Show hosts

Hosts belong to the show's settings, not to an episode. `ShowHosts` is an immutable revision:

```text
ShowHosts {
  hosts: [{speaker_id, display_name, role: teller|listener, character, knowledge_boundary,
           voice_profile_ref}],
  situation,            # who tells whom, and why a listener enjoys being the third person
  revision_id, content_hash
}
```

- `character` describes a person's manner without a biography or topical interests. In evaluation every biography turned into a recurring device.
- `knowledge_boundary` is required for the listening host: she knows what an educated person knows and hears the story for the first time. Without it the second agent adds unverified facts.
- Agent instructions describe the situation and the relationship, not rules of frequency, length or required reactions. Such rules are executed identically in every turn and become tics.
- No speech sample from another recording is used: it does not affect tics and raises a rights question.

An episode refers to an exact `ShowHosts` revision, and `Assignment.speakers` is built from it. Changing hosts or their descriptions creates a new revision and requires a new episode; a started episode is never edited.

## Plan

The plan comes from ordinary planning on the same research and is accepted by its review. The story does not depend on the number of narrators: an accepted plan and its admitted sources stay valid for another format on the same research (`same_story_input`); only `format`, `speakers` and the duration estimate change. Planning never sees the hosts (`story-planning/1`): the planner, plan reviewer and plan reviser of a dialogue episode receive the solo brief with one neutral narrator and the solo instructions, and the plan names only that narrator. The teller's story omits `speaker_contributions`; who the hosts are comes from `hosts` at recording time. Runs pinned before this keep their original planning inputs.

The plan's fields about opened and addressed expectations (`promises_opened`, `promises_addressed`) are the planner's bookkeeping. Agents do not see them: the teller announced them aloud ("I'll tell you later", "remember this").

## Recording

For a dialogue episode the writing run's `draft` stage is recorded instead of written (`WritingRunCommand.recording`, `conversation-recording/1`). Input: the accepted plan, the research materials, `ShowHosts` and the budget. Output: a `WriteOutput` of the hosts' utterances, the same contract the writer produces, so the reading cycle that follows is unchanged. The run pins the teller and listener instructions (`record-teller.md`, `record-listener.md`) and their response schemas in the manifest under `conversation_recording`.

New manifests pin `recorded-turns/5`, the opening prompt and its speaker-bound response schema. The first request generates a short opening exchange from the language, show title when available, cast names and the subject assigned to the storyteller. The model chooses who speaks first, the number of turns and the words. The server validates all speaker IDs and both hosts’ participation before releasing any part. Each host hears the resulting exchange as conversation history. Recordings from v1–v4 replay with the request and turn behavior pinned for their version.

A recording proceeds as follows:

1. Record the opening in one request. Each line goes to its assigned voice and counts toward the first act. The storyteller receives the exchange and takes the next turn to introduce the episode. From here the teller receives the plan, research and clock, and the listener can speak or stay silent.
2. After each paragraph the turn passes to the listening host. She sees the whole conversation and either speaks or stays silent (an explicit silence marker).
3. If she stays silent, the next prepared paragraph plays without a new request. If she speaks, the rest of the preparation is discarded and the teller continues from her words.
4. The teller marks the start of each act with a label such as `[A3]`. The label is not spoken; it drives the clock. The teller also marks the end of the episode.

The clock. An act's budget is the midpoint of the plan's seconds for the act times the speech rate of the voice pair (words per second), counting both hosts. The rate is a measured property of the `VoiceProfile` pair, not a constant: Gemini `ru-ru-concierge-1` with `ru-ru-podcaster-1` speaks 2.5 words per second over five voiced conversations. Before each turn the teller sees the current act's budget, how much has been said in it and in the episode, and the budgets of the acts ahead. The clock is a service block after the cached history and never enters the conversation history. The listening host does not see the clock, and her time is not cut.

Recording limits: number of turns, a cost ceiling, and per-response token limits with room for model reasoning. A response cut by its limit is a failed turn, not an utterance.

## Persistence, retries and accounting

- Each request is a durable physical turn of the `draft` invocation, with its own request, count receipt, provider response and usage. Prepared and discarded paragraphs remain in the teller's response; only spoken ones enter the conversation.
- A rerun rebuilds the conversation from the saved turns; a submitted turn reuses its archived response, so completed paid work is not repeated. An uncertain turn outcome is resolved like other stages, never by resubmission.
- The finished recording is the `draft` output record (`writing-evaluation-output-v1`) with the `ShowHosts` revision and the accepted plan reference. A material continuation revises that saved recording and does not record again.
- Recording cost counts against the episode budget together with the writing stages; the episode report shows it on its own line.

## Readings and revision

The finished recording goes through the existing cycle: listener and fact-check, revision, rereadings, at most two rounds.

- The listener reads the conversation both turn by turn and as a whole: it compares how each host begins and ends turns and reports a recurring manner as one finding listing its places (`listener-dialogue.md`).
- The fact-check is required. The teller speaks confidently and answers from the materials; in evaluation the fact-check found twelve errors in a thirty-minute episode.
- Targeted and sequence revisions use the existing stage with the host descriptions. A connected passage rewritten by one writer turns speech into prose; when a review requires recomposing the whole episode, the episode is recorded again rather than rewritten.

## Synthesis

Each host's `voice_id` binds its speaker to a voice of the episode's synthesis profile; every synthesis part carries `speaker_voices` for the speakers it contains. Parts are cut at whole utterances. Recognition checks the words of a dialogue part as of a solo one, and a phrase replacement is rendered in the voice of the speaker whose utterance it replaces, with neighbouring utterances for intonation.

### Speech and editorial text

The hosts are still asked to write spoken words only. For new dialogues,
`dialogue-speech/1` reserves a standalone italic parenthetical such as
`*(after a pause)*` for a silent performance cue. Its content can be in any
language. Ordinary parentheses, bare words and unrecognized notation remain
speech. The approved text stays intact. No laugh or sound effect is generated.

The same spoken text drives previews, partitioning, synthesis, assembly and
word verification. Utterance IDs keep their original script indices. Character
offsets inside a fragment refer to its spoken text. Cue-only turns have no
audio interval. An entirely silent script fails before a synthesis request.
The production journal and audition requests bind this version at admission.
Earlier requests without it keep their original text and offsets on replay.

## Operating

`episode_cli prepare|start --hosts hosts.json` records the episode as a conversation of the given `ShowHosts`. Without `--hosts` an episode stays solo and its saved configuration keeps its shape.

## Limits of the original cable trial

- The original comparison used evaluation scripts. See [subsequent recording checks](../../evals/reports/operations.md#listening) for the differences between the listening copy and production.
- Audio verification does not check that each utterance sounds in its host's voice; that needs speaker attribution or listening.
- A turn cut by its output limit fails the recording instead of retrying with a larger limit.

- Evidence covers one topic, one voice pair, Russian and about thirty minutes.
- The plan's first act is tight for the solo writer as well; the clock does not fix it.
- The listening host speaks in almost every pause; acceptable by ear, but natural silence is not measured.
- Recurring manners are removed by revision rather than by recording; some may survive two rounds.
