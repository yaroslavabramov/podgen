"""Index pages the researcher admits while it waits on the model.

The writing run's source search embeds every new document when its next stage starts.
Pages admitted by line research are known minutes earlier, while each turn waits on the
provider. The same content-addressed projection is built here, a batch per step, in the
caller's thread; the planner then finds it complete. Indexing is preparation only: a
failure leaves the document for the stage's own refresh and never fails the research.
"""

from collections import deque
from types import SimpleNamespace

from podgen.domain.errors import Conflict
from podgen.retrieval import RetrievalUnavailable


class RunIndexer:
    def __init__(self, index, profile, models=None):
        from podgen.retrieval.config import validate

        self.index, self.profile, self._models = index, validate(profile), models
        self.pending, self.seen, self.builder, self.current = deque(), set(), None, None
        self.prepared = deque()
        self.diagnostics = []

    @classmethod
    def for_run(cls, journal, materials, manifest, run_id):
        from podgen.runtime.evaluation.source_tool_contract import from_manifest
        from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex

        retrieval = (from_manifest(manifest) or {}).get("retrieval")
        if not retrieval or retrieval.get("version") != "hybrid-local/2":
            return None
        index = StreamingSearchIndex(
            journal, materials.shared_ref, retrieval, run_id=run_id, reopen=bool(materials.runtime_admissions)
        )
        return cls(index, retrieval)

    @property
    def search(self):
        if self._models is None:
            from podgen.retrieval.assets import cache_root
            from podgen.retrieval.onnx_models import models

            self._models = models(str(cache_root()))
        return SimpleNamespace(index=self.index, models=self._models, profile=self.profile)

    def add(self, admission):
        if admission.source_id in self.seen or admission.catalog.get("kind") == "research_report":
            return
        from podgen.writing.source_tools.corpus import Source

        self.seen.add(admission.source_id)
        self.index.access.admission_references.append(admission.reference)
        self.pending.append((admission.source_id, Source(admission.title, admission.text, admission.sha256)))

    def _prepare(self, group):
        from podgen.retrieval.streaming_build import pending_documents

        try:
            self.prepared.extend(pending_documents(self.index, group))
        except (RetrievalUnavailable, Conflict) as error:
            # A busy document should not discard the rest of a preparation batch.
            if len(group) == 1:
                self.diagnostics.append(dict(source_id=group[0][0], error=str(error)))
            else:
                for source in group:
                    self._prepare([source])

    def step(self):
        """Embed one batch. False when nothing is left or indexing has stopped."""
        from podgen.retrieval.streaming_build import PREPARE_BATCH, steps

        while True:
            if self.builder is None:
                while not self.prepared and self.pending:
                    self._prepare(
                        [self.pending.popleft() for _ in range(min(PREPARE_BATCH, len(self.pending)))]
                    )
                if not self.prepared:
                    return False
                self.current = self.prepared.popleft()
            try:
                if self.builder is None:
                    self.builder = steps(self.search, *self.current)
                next(self.builder)
                return True
            except StopIteration:
                self.builder = self.current = None
            except (RetrievalUnavailable, Conflict) as error:
                self.diagnostics.append(dict(source_id=self.current[0], error=str(error)))
                self.builder = self.current = None

    def pause(self):
        # Release the document lock before tools fetch pages; the cursor is committed.
        if self.builder is not None:
            self.builder.close()
            self.prepared.appendleft(self.current)
            self.builder = self.current = None

    def fail(self, error):
        """Stop preparing; the stage's own refresh indexes whatever is left."""
        self.diagnostics.append(dict(error=type(error).__name__ + ": " + str(error)[:300]))
        self.pending.clear()
        self.prepared.clear()
        if self.builder is not None:
            try:
                self.builder.close()
            except Exception as closing:
                self.diagnostics.append(dict(error=type(closing).__name__))
        self.builder = self.current = None

    def drain(self):
        while self.step():
            pass
