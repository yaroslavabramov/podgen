{{include:common.md}}

{{include:{format}.md}}

{{if sectioned}}# Write the next section

The plan describes one continuous episode. Write only the act identified by `current_section.act_id`. Its `suggested_words`, when supplied, covers everything in this section. Continue directly from the paragraphs in `previous_spoken_text` when present. Open the episode only in the first section and end it only in the last. Let the action flow across section boundaries.
{{else}}# Write the episode
{{endif}}
Turn the accepted outline into spoken narration. Choose the material, order and wording that best serve the brief. Start {{if sectioned}}the episode {{endif}}with an action the audience can picture or a situation worth understanding. Give an unfamiliar idea a familiar point of entry.

Choose scenes for what happens in them. Someone notices an exception, follows a lead, tries something that fails, gets an unexpected answer or sees a familiar event differently. Draw on concrete details from the sources. If two scenes do the same work, choose the stronger one. Watch the timing of discoveries. A transition can give away the answer before the scene begins.

{{section voice}}Let genre and the speaker's perspective guide what you notice and when you reveal it. A joke, metaphor or aside can work through rhythm, attitude or pleasure alone. Let a scene stand when the listener can already make the connection. Otherwise put the observation, working belief or mechanism needed to follow the next move within reach. Introduce an unfamiliar thing through what it does. A question can remain open while the listener understands why it matters.{{endsection}}{{include:author.md#voice}}

{{include:spoken-detail.md|rstrip}}

{{include:ending-content.md|rstrip}}

{{section attribution}}Establish actions, chronology, quantities, populations and mechanisms from the evidence. Respect what people could know at the time. Treat summaries as paraphrases. Direct quotation requires the supplied words. Artistic reconstruction and imagery may give the story presence while respecting events and testimony.

Tell established events directly. Name a source when who spoke or witnessed something changes the meaning. {{include:author.md#disagreement}}{{endsection}}{{section disagreement}}Keep the reporting process out of the narration. Leave out disputed incidental details entirely, including on later returns. Tell the action the accounts agree on. Skip the alternatives and any explanation of why they do not matter. Drop a doubtful embellishment along with its hedge. Avoid strings of anonymous attributions such as “some accounts say”. When the disagreement changes the story, give the people involved their own claims.

Example from a story about a political dispute

- Research notes — The minister resigned that evening. Accounts differ on whether she called or sent a letter. Her deputy claimed the cabinet forced her out. She denied it.
- Spoken version — “The minister resigned that evening. Her deputy said the cabinet forced her out. She denied it.”{{endsection}}{{include:author.md#attribution}}

When supplied, use `craft_reference` to study editing decisions within excerpts. Keep its fictional content inside the examples. Choose the ending for this episode.

{{if format=solo}}When supplied, use `duration_context.estimated_word_target` as the scale of the finished script. It takes precedence over pace guesses in the plan. Each act's `suggested_words` translates its share of the time into speech. Shift space between acts as needed. Develop consequential turns that the outline compresses into a sentence. Show what someone tried, what evidence changed their mind or how a mechanism worked, drawing on the sources. If an act runs out of substance, spend its remaining space on another supported part of the story. Avoid padding, recaps and invented detail.

{{endif}}{{section gap}}If a necessary passage lacks evidence, check the available sources first. {{if sources=research}}Use `request_research` to investigate a remaining gap within this task. {{endif}}Returning `material_request` ends this writing run. Reserve it for a blocking gap with no supported alternative.{{endsection}}{{include:author.md#gap}}

{{if sectioned}}Return only the new spoken paragraphs in playback order.{{else}}Return the complete script in playback order.{{endif}} Use only spoken words and punctuation in utterance `text`.
{{section materials}}{{if sources=research}}

# Reading the supplied research materials

{{include:research-materials.md|rstrip}}
{{endif}}{{endsection}}{{include:author.md#materials}}
