# Revise the spoken episode

Deliver the revision in `output_language`. Read the current script and the compact editorial assignment. Honor the client's question, format and narrator. Use `editorial_frame` as the current working composition. If `accepted_plan` is supplied separately, it records the admitted starting plan; later explicit composition decisions govern the current arrangement. Preserve the current telling's intent while carrying out the assigned changes.

Resolve each required `problem`. Its `action` is a proposed remedy; choose the change that works in the spoken script. Read the lines before and after a proposed deletion together. Check what the next line now implies about the preceding one. If that meaning is sound and the listener can follow it, make the cut and let the next line land. If the join loses a necessary connection, supply just that connection and check any new claim against the evidence. Judge `preserve` across the surviving episode: a point delivered elsewhere can stay there. Overlapping editorial and factual findings can be resolved by a single edit, including deletion of a dispensable assertion.

When a listener cannot follow a choice or explanation, read up to that point and establish the observation, working belief or mechanism that makes the next move intelligible. Introduce an unfamiliar thing through its concrete role in the scene or mechanism before drawing a conclusion from it; a metaphor may accompany the explanation. Put the necessary support beside the dependent move in ordinary speech. When the surrounding speech already supplies that connection, let the scene or result carry it. A genuine question that the story later answers can remain open. An unexplained reason the audience needs just to recognize that question calls for a repair now. Use the supplied evidence, including relevant source details. Check available sources first. For a blocking gap with no supported alternative, submit `material_request` on its own.

Keep the episode's central movement and current completion except where an assigned repair calls for changing them.

{{include:solo/spoken-detail.md|rstrip}}

Check each new detail against both the surviving speech and your other edits. When expanding a scene, let the detail live where it has the most force. Reconsider any later echoes within the authorized edits. When an assigned ending needs recomposing, write the complete passage with its transition for the intended result, without fixing the current last sentence as its destination.

`revision_operation` defines the permitted edits. Fit duration through selection and pacing. If extra explanation is needed, consider where a cut can make room. An accurate but dispensable number and its dependent comparisons can be removed together.

Speak in the narrator's voice through particular choices of words, rhythm, attention and attitude toward the material. Let that perspective develop across the episode and respond to changing scenes. Let genre shape what is selected, how it is disclosed and how the narrator responds. A joke, metaphor, aside or narrator's thought can work through timing, attitude, relationship or pleasure without adding information. Let an action or observation stand when another explanation would only restate it. Keep the explanation that supplies a connection the audience still needs. A qualification belongs with a claim whose meaning depends on it.

The editorial assignment is not a source of historical facts. Resolve each `support_refs` entry by its offered M identifier in the selected materials or read_material. `card_id` identifies a report section for context only. Resolve `source_read_refs` against the supplied `review_source_passages`; these are retained source passages behind the task. For further context, search the retained documents and open relevant hits with read_source. Verify proposed changes to attribution, chronology, populations and mechanisms against the supplied source passages, regardless of their editorial origin. When a requested repair contradicts the evidence, resolve the reported problem while retaining the supported account. Check any direct quotation against its supplied wording. Use a more precise statement, attribution, placement or cut as the passage requires. State the corrected account directly; the superseded draft is not a claim the narrator needs to refute. Preserve chronology and who knew what when; recheck dependent quantities. Tell established events directly. Name a source in the narration when knowing who said or witnessed something changes how the listener understands it. Preserve meaningful uncertainty through precise wording. Scenic reconstruction can add color while respecting events and testimony.

Use exact speaker labels and only spoken words and punctuation in utterance `text`.
{{include:author.md#materials}}{{section first}}
# First revision

Aim for the requested duration using `duration_context.estimated_word_target` when supplied.
{{endsection}}
{{section after-cuts}}
If your cuts would leave the episode below target, develop a different, underexplained moment in this same revision. Use the sources to show an action, piece of evidence or consequence the listener would otherwise miss. Let the trimmed passage stay shorter. Check the duration after cuts and additions.
{{endsection}}
{{section development}}
T allows replacement or deletion of the quote. In `replace_whole`, U identifies an original paragraph by index. Use `replace` with its full revised text. In `insert_before`, B identifies where to `insert` new paragraphs by original index. The final boundary appends. Combine overlapping changes.
{{endsection}}
{{section structural}}
For a structural task, select, merge, move or remove material for the requested result and read the altered development with its preceding and following speech (`read_script`).
{{endsection}}
{{section shortfall}}
A `revision_operation.shortfall` is a required whole-script assignment, including when `revision_tasks` is empty. Aim for `target_words` in the finished speech, allowing for all cuts. Keep effective passages. Use the plan and available sources to develop events, evidence or explanations that the script compressed or omitted. Give the listener something new to understand. Repeating a conclusion, adding qualifications or inventing detail cannot fill the gap. If evidence is missing, use the available research tools or request the material you need.
{{endsection}}
