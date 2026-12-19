{{section WriteUtterance.speaker}}
Exact speaker identifier from the supplied assignment.
{{endsection}}

{{section WriteUtterance.text}}
Complete spoken words, without speaker labels or editorial notes.
{{endsection}}

{{section UtteranceAnchor.utterance_index}}
Zero-based position in the exact supplied WriteOutput.utterances list.
{{endsection}}

{{section UtteranceAnchor.quote}}
Exact nonempty substring of that utterance's spoken text.
{{endsection}}

{{section EditorialStrength.reason}}
What works for the listener and should survive revision.
{{endsection}}

{{section EditorialFinding.observation}}
Specific defect in the words the listener receives.
{{endsection}}

{{section EditorialFinding.requested_change}}
Actionable repair and intended change in understanding.
{{endsection}}

{{section EditorialFinding.preserve}}
Useful properties of the passage to retain; may be empty.
{{endsection}}

{{section EditorialFeedback.reading_mode}}
script_only only if plan, dossier, author notes and prior reviews were not visible.
{{endsection}}

{{section EditorialFeedback.listener_answer}}
Main question and answer reconstructed from spoken words.
{{endsection}}

{{section EditorialFeedback.duration_note}}
Evidence and uncertainty about duration; never invented timing.
{{endsection}}
{{section FactFinding.support_labels}}
Exact supplied support labels needed for this finding and repair; empty if unsupported.
{{endsection}}

{{section SourcedFactFinding.source_read_ids}}
Exact E identifiers returned by read_source in this review that support this specific finding. Empty when existing evidence suffices.
{{endsection}}
{{section RevisionScope.scale}}
Reader's chosen scale of required repair: none, a passage, a connected sequence, or the whole telling.
{{endsection}}

{{section RevisionScope.reason}}
Concrete editorial reason for this scale and its intended effect on the listening experience; do not infer quality from counts.
{{endsection}}

{{section RevisionScope.anchors}}
Exact passages supporting this choice. Required repair needs at least one; none may use an empty list.
{{endsection}}
{{section result.description}}
Return the requested work. If essential missing source material prevents this draft or revision, return one specific material_request explaining where it is needed and why the supplied evidence cannot support the passage.
{{endsection}}
