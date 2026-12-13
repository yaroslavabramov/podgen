"""Pages a researcher reads become the writing run's sources through its normal acquisition."""


class RunSourceReader:
    def __init__(self, resolver, store, guard=lambda: None, admitted=None):
        from podgen.writing.research_materials.views import texts

        self.resolver, self.store, self.guard = resolver, store, guard
        self.admitted = admitted
        self.packet_texts = texts(resolver.materials)
        self.cache = {}
        self.documents = None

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

    def source_for(self, url, saved):
        """This run's name for a page a journaled read named.

        A resumed line can belong to an order another run began. A source name is local to a run,
        so it is reused only when it names the same document here; otherwise the page is admitted
        to this run. Without a readable page the read supports no finding.
        """
        from podgen.domain.errors import ContractError
        from podgen.research.hosted.corpus_acquisition import document_url
        from podgen.research.materials.resolver import same_document

        try:
            canonical = document_url(url)
        except (ValueError, ContractError):
            return None
        if self.documents is None:
            # One authorized batch for the whole resume, shared with the texts quotes are checked in.
            self.documents = {
                s.source_id: (s.reported_url, s.resolved_url)
                for s in self.resolver.materials.packet.sources
                if s.document
            }
            for admission in self.admissions():
                self.cache.setdefault(admission.source_id, str(admission.text))
                catalog = admission.catalog
                self.documents[admission.source_id] = (
                    catalog.get("reported_url"),
                    catalog.get("resolved_url"),
                )
        if any(known and same_document(known, canonical) for known in self.documents.get(saved, ())):
            return saved
        return self.read(url, 0, 1).get("source_id")

    def read_many(self, requests, window):
        from .pinning import BATCH_READS, SEARCH_FIRST

        if self.resolver.research_backend not in (BATCH_READS, SEARCH_FIRST):
            return [self.read(url, start, window) for url, start in requests]
        with self.store.lock():
            resolutions = self.resolver.documents(self.store, [url for url, _ in requests], self.guard)
            return [
                self._window(url, start, window, resolution)
                for (url, start), resolution in zip(requests, resolutions, strict=True)
            ]

    def read(self, url, start, window):
        with self.store.lock():
            return self._window(url, start, window, self.resolver.document(self.store, url, self.guard))

    def acquire_urls(self, urls):
        """Bind candidates to full retained documents without producing model windows."""
        with self.store.lock():
            resolutions = self.resolver.documents(self.store, urls, self.guard)
            return {url: self._bind(resolution) for url, resolution in zip(urls, resolutions, strict=True)}

    def _bind(self, resolution):
        result = resolution.result
        if result.get("status") != "resolved":
            return None
        source_id = result["source_id"]
        for admission in resolution.admissions:
            if admission.source_id == source_id:
                if source_id not in self.cache:
                    self.cache[source_id] = str(admission.text)
                if self.documents is not None:
                    catalog = admission.catalog
                    self.documents[source_id] = (catalog.get("reported_url"), catalog.get("resolved_url"))
                if self.admitted is not None:
                    self.admitted(admission)
        return source_id

    def _window(self, url, start, window, resolution):
        result = resolution.result
        source_id = self._bind(resolution)
        if not source_id:
            return dict(status=result.get("status", "unavailable"), url=url, error=result.get("error"))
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
