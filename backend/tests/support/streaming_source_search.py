"""Shared streaming source search test inputs and helpers."""

from contextlib import contextmanager

from tests.source_search_support import TinyModels


class CharacterModels(TinyModels):
    largest_window = 0
    largest_batch = 0
    fail_at = None
    batches = 0

    def offsets(self, text):
        self.largest_window = max(self.largest_window, len(text))
        return [(i, i + 1) for i in range(len(text))]

    def embed(self, texts):
        self.batches += 1
        if self.batches == self.fail_at:
            raise RuntimeError("interrupted inference")
        self.largest_batch = max(self.largest_batch, len(texts))
        return super().embed(texts)


class CountingIndex:
    def __init__(self):
        self.states, self.count = {}, 0

    def check_access(self):
        pass

    def refresh_dependencies(self):
        self.check_access()

    @contextmanager
    def document(self, source, doc, code):
        yield self.begin_document(source, doc, code)

    def begin_document(self, source, doc, code):
        return self.states.setdefault(source, dict(completed=False, cursor_position=0))

    def append_batch(self, source, doc, ranges, code, vectors, *, previous, cursor, texts=None):
        state = self.states[source]
        assert state["cursor_position"] == previous
        self.count += len(ranges)
        state.update(cursor_position=cursor, completed=cursor == len(doc.text))

    def finish_empty(self, source):
        self.states[source]["completed"] = True
