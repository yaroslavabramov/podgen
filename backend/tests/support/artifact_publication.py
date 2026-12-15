"""Shared artifact publication test inputs and helpers."""

from sqlalchemy import event


def transaction_guard(repo, monkeypatch, finalize):
    """AUTOCOMMIT run locks are allowed; storage cannot hold a SQL transaction."""
    active = set()

    def begin(connection):
        if connection.get_execution_options().get("isolation_level") != "AUTOCOMMIT":
            active.add(connection)

    def end(connection):
        active.discard(connection)

    for name, listener in (("begin", begin), ("commit", end), ("rollback", end)):
        event.listen(repo.database.engine, name, listener)
        finalize(lambda name=name, listener=listener: event.remove(repo.database.engine, name, listener))
    for name in ("read", "iter_read", "publish", "verify_existing"):
        original = getattr(repo.objects, name)

        def checked(*args, _original=original, **kwargs):
            assert not active, "object I/O inside artifact SQL transaction"
            return _original(*args, **kwargs)

        def stream(*args, _original=original, **kwargs):
            assert not active, "object I/O inside artifact SQL transaction"
            for chunk in _original(*args, **kwargs):
                assert not active, "object I/O inside artifact SQL transaction"
                yield chunk

        monkeypatch.setattr(repo.objects, name, stream if name == "iter_read" else checked)
