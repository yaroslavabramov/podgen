"""Shared runtime operation boundaries test inputs and helpers."""


class RemoteStore:
    def __init__(self, repo, on_read=lambda: None):
        self.repo, self.store, self.on_read = repo, repo.objects, on_read

    def __getattr__(self, name):
        return getattr(self.store, name)

    def read(self, project, blob):
        assert self.repo._read_authorization.get().transaction is None
        data = self.store.read(project, blob)
        callback, self.on_read = self.on_read, lambda: None
        callback()
        return data

    def iter_read(self, project, blob):
        assert self.repo._read_authorization.get().transaction is None
        yield from self.store.iter_read(project, blob)
        callback, self.on_read = self.on_read, lambda: None
        callback()
