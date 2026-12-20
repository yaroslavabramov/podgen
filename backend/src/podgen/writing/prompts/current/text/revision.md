{{section targeted}}
Use only the offered targets and operations. Keep all other speech intact.
{{endsection}}

{{section sequence}}
For each edited range_id return the complete replacement utterances in order, including everything to keep. Rebuild the scene's development and connections rather than limiting yourself to substitutions at the quoted problems. You may merge, move or remove material within the range. Outside it, use only separately offered targets.
{{endsection}}

{{section reply_to}}
A text target with reply_to covers a reply opening. Change it only to repair a dependency broken by your direct edit to that zero-based preceding turn or by replacing a sequence containing it. An insertion or another conditional reply edit cannot authorize it. Leave a reply that still works untouched.
{{endsection}}

{{section shortfall}}
First apply the required edits together, then check words_to_minimum in the last tool result. If there are no tasks, use the initial shortfall. If still short, use the sources to develop a different underexplained event or consequence. Check the joins and word count. The accepted editorial decisions supersede the starting outline. Leave deliberate cuts in place. The minimum is sufficient. Approach target_words only when the material earns the time. If nothing useful remains, finish short instead of padding or inventing.
{{endsection}}

{{section constraint}}
Read the offered passage with the surviving script. Return one delete of the only target if cutting it alone resolves the assignment without loss of necessary meaning. If it does not, return no edits and explain why in decline_reason.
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
{{section TerminalCutRevision.edits}}
Delete the offered passage only if the surviving dialogue resolves the assigned problem.
{{endsection}}

{{section TerminalCutRevision.decline_reason}}
If a cut alone cannot safely resolve the assignment, return no edits and explain why.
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
