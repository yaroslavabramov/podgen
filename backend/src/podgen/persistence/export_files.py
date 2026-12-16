"""Private staging and final, fresh authorization for one local export tree."""

import json
import os
from contextlib import contextmanager
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

from podgen.domain.errors import Conflict

from .read_authorization import read_operation


@contextmanager
def staged_files(directory):
    """Keep partial files outside the destination until every check succeeds."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".export-stage-", dir=directory.parent) as temporary:
        staged = Path(temporary)
        yield staged
        for root, _, files in os.walk(staged, topdown=False):
            if not files:
                continue
            target = directory / Path(root).relative_to(staged)
            target.mkdir(parents=True, exist_ok=True)
            # A consumer uses the summary to distinguish a finished archive.
            for name in sorted(files, key=lambda item: item in ("run.json", "status.json")):
                os.replace(Path(root) / name, target / name)


class ExportFiles:
    """One episode and its children publish together. No SQL handles are retained."""

    def __init__(self, target, staged, private):
        self.target, self.staged, self.private = target, staged, private
        self._checks = []

    def check(self, callback):
        self._checks.append(callback)

    def ledger(self, authorize):
        """Spool selected identities on disk. Never retain bodies or live grants."""
        path = self.private / f"refs-{len(self._checks)}"
        path.touch()

        def verify():
            with path.open(encoding="utf-8") as stream:
                for group in batched(map(json.loads, stream), 64):
                    authorize(group)

        self.check(verify)

        def add(values):
            with path.open("a", encoding="utf-8") as stream:
                for value in values:
                    stream.write(json.dumps(value) + "\n")

        return add

    def verify(self):
        for check in self._checks:
            check()


@contextmanager
def export_files(folder, repo, *, owner=None):
    """Child bindings always refer to the real destination, even during staging."""
    folder = Path(folder)
    if folder.is_symlink() or any(path.is_symlink() for path in folder.rglob("*")):
        raise Conflict("unsafe_export_symlink")
    if owner is not None:
        staged = owner.staged / folder.relative_to(owner.target)
        yield staged, owner
        return
    with staged_files(folder) as staged, TemporaryDirectory(dir=staged.parent) as private:
        files = ExportFiles(folder, staged, Path(private))
        with read_operation(repo, fresh=True):
            yield staged, files
        # The writer's operation has finished. All selected roots, including
        # earlier pages without a blob, must still be readable before publication.
        with read_operation(repo, fresh=True):
            files.verify()
