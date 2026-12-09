"""Pages a researcher reads become the writing run's sources through its normal acquisition."""


class RunSourceReader:
    def __init__(self, resolver, store, guard=lambda: None, admitted=None):
        from podgen.writing.research_materials.views import texts

        self.resolver, self.store, self.guard = resolver, store, guard
        self.admitted = admitted
        self.packet_texts = texts(resolver.materials)
        self.cache = {}

    def _packet_text(self, source_id):
        source = next(s for s in self.resolver.materials.packet.sources if s.source_id == source_id)
        return self.packet_texts[source.document]

    def admissions(self):
        return self.resolver.restore(run_id=self.store.run_id, guard=self.guard)

    def text(self, source_id):
        if source_id not in self.cache:
            if any(s.source_id == source_id for s in self.resolver.materials.packet.sources):
                self.cache[source_id] = str(self._packet_text(source_id))
            else:
                # A resumed line reads saved tool results; its pages are this run's admissions.
                for admission in self.admissions():
                    self.cache.setdefault(admission.source_id, str(admission.text))
        return self.cache[source_id]

    def read(self, url, start, window):
        resolution = self.resolver.document(self.store, url, self.guard)
        result = resolution.result
        if result.get("status") != "resolved":
            return dict(status=result.get("status", "unavailable"), url=url, error=result.get("error"))
        source_id = result["source_id"]
        for admission in resolution.admissions:
            if admission.source_id == source_id:
                self.cache[source_id] = str(admission.text)
                if self.admitted is not None:
                    self.admitted(admission)
        text = self.text(source_id)
        start = max(0, min(int(start), len(text)))
        end = min(len(text), start + window)
        return dict(
            status="resolved",
            source_id=source_id,
            title=result.get("title"),
            length=len(text),
            start=start,
            end=end,
            next_start=end if end < len(text) else None,
            text=text[start:end],
        )
