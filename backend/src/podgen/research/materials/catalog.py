"""The material lock owns one ordered catalog, including reports and inherited sources."""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.text_source import VerifiedText
from podgen.research.hosted.journal import ResearchJournal
from podgen.sources.material_requests import SourceAdmission

from .admission_reads import BATCH, load_batch
from .inheritance import freeze, verified_entries


@dataclass(frozen=True)
class AdmissionPrefix:
    """A contiguous set of already resolved handles. Each use needs fresh authority."""

    run_id: UUID
    shared_ref: RuntimeRef
    items: tuple[SourceAdmission, ...]

    def belongs_to(self, store, shared_ref):
        # A verified text handle is bound to the repository that will read its bytes.
        return (
            self.run_id == store.run_id
            and self.shared_ref == shared_ref
            and all(
                isinstance(item.text, VerifiedText)
                and item.text.repo is store.repo
                and item.text.project == store.project
                for item in self.items
            )
        )


def restore(journal, run_id, materials, *, parent_run_ids=()):
    """Cold admission, continuations and explicit reads all use the same ordered catalog."""
    store = ResearchJournal(journal.repo, journal.project, run_id)
    with store.read_operation():
        inherited = store.get("material-inheritance")
        if inherited is not None:
            return AdmissionCatalog(store, materials, inherited).snapshot()
        store.repo.authorize_runtime(store.project, materials.shared_ref)
    with store.lock():
        frozen = store.get("material-inheritance")
        if frozen is None:
            frozen = freeze(journal, store, materials, lambda: None, parent_run_ids)
    return AdmissionCatalog(store, materials, frozen).snapshot()


class MaterialJournal(ResearchJournal):
    """A checkout lasts for exactly one exclusive material operation."""

    def __init__(self, journal, run_id, materials, parent_run_ids):
        super().__init__(journal.repo, journal.project, run_id)
        self.journal, self.materials, self.parents = journal, materials, parent_run_ids
        self._catalog = None

    @contextmanager
    def checkout(self, *, guard=lambda: None, keys=()):
        with super().lock():
            records = self.for_generation().get_many(("material-inheritance", *keys))
            frozen = records.pop("material-inheritance", None)
            if frozen is None:
                frozen = freeze(self.journal, self, self.materials, guard, self.parents)
            self._catalog = AdmissionCatalog(self, self.materials, frozen)
            try:
                yield records
            finally:
                self._catalog = None

    @property
    def catalog(self):
        if self._catalog is None:
            raise RuntimeError("material_catalog_requires_lock")
        return self._catalog


class AdmissionCatalog:
    """Own the next local position and all identifiers until the lock is released.

    A restored writer supplies the previous prefix. Another intake may have
    appended since that read, so always check the tail under the material lock.
    Only source handles survive a remote read. Every delivery rechecks access.
    """

    def __init__(self, store, materials, inherited):
        self.inherited = inherited
        self.store, self.materials = store, materials
        self.position = 0
        self.sources = {}
        self._handles = {}
        self._rows = {}
        self._loaded = False

    def _register(self, ref, source, handle=None):
        identity = source["source_id"]
        if identity in self.sources:
            raise ContractError("research_inherited_source_id_collision")
        self.sources[identity] = (ref, source)
        if ref == self.store.ref(f"material-admission:{self.position}"):
            self.position += 1
        if handle is not None:
            self._handles[ref] = handle

    def open(self):
        if self._loaded:
            return self
        store = self.store
        prefix = getattr(self.materials, "admission_prefix", None)
        previous = []
        if prefix is not None and prefix.belongs_to(store, self.materials.shared_ref):
            for item in prefix.items:
                ref = RuntimeRef.model_validate(item.catalog["admission_ref"])
                self._register(ref, item.catalog, item)
                previous.append(ref)
        with store.read_operation():
            for row in verified_entries(store, self.materials, self.inherited, previous):
                ref = RuntimeRef.model_validate(row["_admission_ref"])
                self._register(ref, row["source"])
                self._rows[ref] = row
            if previous:
                store.repo.authorize_runtime_many(store.project, previous)
        self._loaded = True
        return self

    def load(self, refs, *, dependencies=()):
        requested = tuple(dict.fromkeys(refs))
        with self.store.read_operation():
            missing = [ref for ref in requested if ref not in self._handles]
            for batch in batched(missing, BATCH):
                items = load_batch(self.store, [self._rows[ref] for ref in batch])
                self._handles.update(zip(batch, items, strict=True))
            self.store.repo.authorize_runtime_many(self.store.project, (*requested, *dependencies))
        return {ref: self._handles[ref] for ref in requested}

    def verified(self, refs):
        found = self.load(refs)
        for item in found.values():
            item.verify()
        # Text verification may have needed remote I/O.
        self.store.repo.authorize_runtime_many(self.store.project, tuple(found))
        return found

    def appended(self, ref, admission):
        if ref != self.store.ref(f"material-admission:{self.position}"):
            raise ContractError("research_admission_prefix_mismatch")
        if admission.source_id != admission.catalog["source_id"]:
            raise ContractError("research_admission_id_mismatch")
        self._register(ref, admission.catalog, admission)

    def snapshot(self, guard=None):
        if guard is not None:
            guard()
        with self.store.read_operation():
            self.open()
            items = self.load(
                (ref for ref, _ in self.sources.values()),
                dependencies=(self.materials.shared_ref, self.store.ref("material-inheritance")),
            )
            return tuple(items.values())
