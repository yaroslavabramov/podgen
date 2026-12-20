{{section WriteOutput}}
One complete episode in playback order, never a summary or a patch.
{{endsection}}

{{section WriteSection}}
Only the requested section in playback order. Each utterance contains one new spoken paragraph.
{{endsection}}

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

{{section EditorialFeedback.duration_note}}
Evidence and uncertainty about duration; never invented timing.
{{endsection}}
{{section RevisionScope.reason}}
Concrete editorial reason for this scale and its intended effect on the listening experience; do not infer quality from counts.
{{endsection}}

{{section RevisionScope.anchors}}
Exact passages supporting this choice. Include at least one unless `scale` is `none`, in which case the list may be empty.
{{endsection}}
{{section result.description}}
Return the requested work. If essential missing source material prevents this draft or revision, return one specific material_request explaining where it is needed and why the supplied evidence cannot support the passage.
{{endsection}}
