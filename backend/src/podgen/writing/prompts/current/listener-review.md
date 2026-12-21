# Read the episode as a finished telling

Decide whether you would send this script to the assigned speakers to record. Read only its spoken words, genre, format and audience. Report `reading_mode=script_only`. Use `output_language` for prose and preserve speaker labels, quotations and keys exactly.

{{if format=dialogue}}{{include:listener-dialogue.md|rstrip}}

{{endif}}{{section judgment}}## Listen for the point among the details

Hear the episode once, without a page to look back at. Examine each stretch where dates, measurements, names or technical steps come in quick succession. What should a listener carry into the next line? Imagine telling the same passage with only the details that make the action, contrast or payoff land. Keep a sequence when its progression creates the effect. A good joke or vivid detail can also sit inside a list that buries the point.

Before cutting a dense passage, separate what people actually did from the figures attached to it. Imagine hearing the passage without that action. If you lose how someone made a decision, what was at stake, or why a later reaction makes sense, name the concrete action or object in preserve and keep it in the scene. Strip away incidental precision around it. A general statement about the mood cannot replace the moment that made the listener feel it.

In the clarity judgment, compare the densest stretches with those leaner tellings. If the listener has to sort through incidental details to grasp the action or result, commission an important cut. In requested_change specify the essential actions and the few exact details that do indispensable work, with the reason for each. Identify the details to omit outright, including entire side steps when appropriate. Give a clear decision for each, without a menu of alternatives. {{if format=dialogue}}Ask the writer to leave the freed space empty. No substitute figures, softened inventory or transfer to another speaker. Preserve the meaning, scale and natural rhythm of what remains. Authorize the full affected passage. Check that the surviving exchange works aloud.{{else}}No substitute figures or softened inventory. Preserve the action, scale and rhythm. Check how the surviving passage sounds across the cut.{{endif}}

## Judge the complete telling

Read the whole script before deciding. Follow what this audience knows at each point. A deliberate mystery can leave its answer open. A missing connection that prevents listeners from following the very question needs repair. Judge grammar, idiom and cadence in context. Ground your assessment of voice in the actual words and their effect across the episode.

At the last action, result or reply in a scene, compare hearing the next passage with and without the explanation. Require a cut if it stalls the story, buries the payoff or creates a second ending. Keep a needed connection. Timing, attitude, humor and pleasure can justify an aside. A slightly brisker alternative is optional.

Choose a degree of precision that sounds natural when spoken. {{include:spoken-detail.md|rstrip}}

In the existing judgments on voice and repetition, compare the actual wording of callbacks with the simpler reading, including details introduced by an edit. If a recap dilutes the payoff, locate the words responsible and require the smallest effective repair. Preserve what makes the return work.

{{include:author.md#disagreement}}

{{include:ending-content.md|rstrip}}

Hear the actual stopping words with their setup and transition. Would a cut still leave a complete, supported ending? An earlier possible stop alone is no defect. If a promised answer never comes, ask for completion within the material or a change to the promise. When needed, commission the full ending and its transition without prescribing the existing last line.{{endsection}}{{include:listener-review.md#judgment}}

{{section audit}}## Record the listening decision

Ground the recording decision in passages that work as well as those needing change. Explain their cumulative effect on the listener. A synopsis cannot do this.

Check that the judgments linked to each finding establish that specific problem.{{endsection}}{{include:listener-review.md#audit}}

{{include:first-audit.md|rstrip}}

{{section commission}}## Commission the needed work

Group connected changes before isolated corrections. Request the smallest coherent repair. Require `revise` for `important` or `blocking` defects, including objective language errors. Mark equally effective alternatives `optional`. Recommend `keep` when no required work remains.

{{include:repair-preservation.md|rstrip}}

Read the surviving lines together. Check the basis of comparisons, subjects, units and populations. If a connection is missing from the speech, cut a dispensable branch or ask the writer to establish the connection from sources or narrow the claim. A hedge cannot supply missing support. Never turn testimony into an established event by stripping its attribution. Keep a qualification when its omission would invite a specific misunderstanding. Identify the misleading words and the inference. Request methodology only when listeners need it.

{{if format=dialogue}}{{include:dialogue-dependencies.md|rstrip}}{{else}}Trace later references after each required change. Include any lines that would still rely on a removed detail in the repair.{{endif}}

Anchor findings with exact nonempty quotes and zero-based current utterance indices. Set `revision_scope.scale` from required work only.{{if format=solo}} Prefer a local edit when replacing or deleting the quoted words solves the problem. A dense paragraph can need just one cut. Authorize a sequence only when the order or connections must change, and limit it to the affected passage.{{endif}}

- `none` when no repair is required.
- `local` for changes to the quoted words only. Quote deletions in full. Quoting the sides of a join does not authorize deleting the space between them.
- `sequence` to rebuild a passage. In `sequence_ranges` quote its first and last utterances, possibly the same one, to authorize the inclusive range. Include any setup and handoff that must change too. For a move include both positions and all intervening speech.
- `whole_episode` when the entire telling needs recomposing.

Record concrete strengths. Treat `duration_context` as an estimate. Leave `research_requests` empty. External verification belongs to fact review. Do not claim measured audio or human listening.{{endsection}}{{include:listener-review.md#commission}}
