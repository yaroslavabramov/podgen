{{section targeted}}
Use only the offered targets and operations. Keep all other speech intact.
{{endsection}}

{{section sequence}}
For each edited range_id return the complete replacement utterances in order, including everything to keep. Rebuild the scene's development and connections rather than limiting yourself to substitutions at the quoted problems. You may merge, move or remove material within the range. Outside it, use only separately offered targets.
{{endsection}}

{{section dialogue_edits}}
Use the original zero-based script indices throughout. Replace or delete any whole turn with U followed by its index. Insert new turns with B followed by the index to insert before, or the original turn count to append. Combine changes to the same turn or insertion point in one edit.
{{endsection}}

{{section turn}}
The complete revised turn in the original speaker's voice, including all words to keep.
{{endsection}}

{{section dialogue_sequence}}
Return the complete exchange for each range_id you rebuild, in playback order. Include every change inside that range in its replacement. Use edits for changes elsewhere.
{{endsection}}

{{section Composition}}
The working narrative choices selected with this script, not new client requirements.
{{endsection}}

{{section Composition.decisions}}
Selected changes of emphasis, order or disclosure and their reasons; may be empty.
{{endsection}}

{{section ReplaceText.text}}
Complete replacement for this offered text range only.
{{endsection}}
{{section replace_text}}
Replace one exact, unique quote in the current utterance, or use null for the whole utterance. Keep its speaker and index. Indices are stable throughout this revision. Calls run in order. Batch independent edits together.
{{endsection}}

{{section delete_text}}
Delete an exact, unique quote, or use null to remove this entire utterance. Other indices stay fixed.
{{endsection}}

{{section insert_text}}
Insert new spoken utterances before a current index, or append with null. The result assigns new stable indices in speech order.
{{endsection}}

{{section move_text}}
Move the inclusive passage from first_index through last_index in current speech order to before another index, or to the end with null. Preserve the words, speakers and indices.
{{endsection}}

{{section read_script}}
Read the current inclusive passage in speech order. Use null for the start or end of the script. Both null reads the whole script. Read affected joins to check the flow or recover after an edit error.
{{endsection}}

{{section version}}
Apply your changes with the script tools. Check their results and correct failed edits. Finish with the latest successful version number, starting from 0. Update composition only if your narrative choices changed.
{{endsection}}
