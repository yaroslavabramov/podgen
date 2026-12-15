"""Append-only source additions scoped to one writing run, with exact retained bytes."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.text_source import verified_text
from podgen.sources.material_requests import SourceAdmission

from .sources import freeze_sources

BATCH = 64


def own_entries(journal):
    """Admissions are numbered without gaps; read them in authorized batches, not one by one."""
    index = 0
    while True:
        keys = [f"material-admission:{i}" for i in range(index, index + BATCH)]
        rows = journal.get_many(keys)
        for key in keys:
            row = rows.get(key)
            if row is None:
                return
            yield dict(row, _admission_ref=journal.ref(key).model_dump(mode="json"))
        index += BATCH


def entries(journal):
    inherited = journal.get("material-inheritance") or {}
    refs = inherited.get("admission_refs", [])
    for offset in range(0, len(refs), BATCH):
        batch = refs[offset : offset + BATCH]
        rows = journal.repo.get_runtime_many(
            journal.project, [RuntimeRef.model_validate(ref) for ref in batch]
        )
        for row, ref in zip(rows, batch, strict=True):
            yield dict(row, _admission_ref=ref)
    yield from own_entries(journal)


def load_admission(journal, row):
    source = dict(
        row["source"],
        admission_ref=row.get("_admission_ref") or journal.ref(row["record_key"]).model_dump(mode="json"),
    )
    if source.get("kind") == "research_report":
        ref = RuntimeRef.model_validate(source["report_ref"])
        saved = journal.repo.get_runtime(journal.project, ref)
        blob = BlobRef.model_validate(saved["report_text_blob"])
        if blob.sha256 != row["sha256"]:
            raise ContractError("research_added_report_hash_mismatch")
        text = verified_text(journal.repo, journal.project, ref, blob)
        text.verify()
        return SourceAdmission(source["source_id"], source["title"], text, blob.sha256, ref, source)
    ref = ArtifactRef.model_validate(source["representation_ref"])
    representation = journal.repo.get(journal.project, ref).payload
    if representation["source_revision_ref"] != source["source_revision_ref"]:
        raise ContractError("research_added_source_revision_mismatch")
    blob = BlobRef.model_validate(representation["canonical_text_blob"] or representation["content_blob"])
    if blob.sha256 != row["sha256"]:
        raise ContractError("research_added_source_hash_mismatch")
    text = verified_text(journal.repo, journal.project, ref, blob)
    text.verify()
    return SourceAdmission(source["source_id"], source["title"], text, blob.sha256, ref, source)


class DocumentAdmissions:
    """Allocate gapless record positions and source IDs under the writing run lock."""

    def __init__(self, journal, materials, *, aliases=False):
        self.journal, self.materials = journal, materials
        self.aliases = aliases
        self.position = 0
        self.number = max((int(s.source_id[1:]) for s in materials.packet.sources), default=0)
        self.known = {}
        for row in entries(journal):
            ref = RuntimeRef.model_validate(row["_admission_ref"])
            if ref == journal.ref(row["record_key"]):
                self.position += 1
            name = row["source"]["source_id"]
            if name.startswith("S"):
                self.number = max(self.number, int(name[1:]))
                self.register(row["url"], row["source"], ref)

    def register(self, url, source, ref):
        self.known.setdefault(url, ref)
        if self.aliases and source.get("resolved_url"):
            from podgen.research.hosted.corpus_acquisition import canonical_url

            if resolved := canonical_url(source["resolved_url"]):
                self.known.setdefault(resolved, ref)

    def load(self, urls):
        """Reauthorize matching references after downloads, once per unique source."""
        refs = list(dict.fromkeys(self.known[url] for url in urls if url in self.known))
        loaded = {}
        with self.journal.read_operation():
            for offset in range(0, len(refs), BATCH):
                batch = refs[offset : offset + BATCH]
                rows = self.journal.repo.get_runtime_many(self.journal.project, batch)
                for ref, row in zip(batch, rows, strict=True):
                    loaded[ref] = load_admission(
                        self.journal, dict(row, _admission_ref=ref.model_dump(mode="json"))
                    )
        return loaded

    def admit(self, url, outcome):
        if url in self.known:
            return self.load([url])[self.known[url]]
        admission = _publish_document(
            self.journal, self.materials, url, outcome, self.number + 1, self.position
        )
        if admission:
            self.number += 1
            self.position += 1
            self.register(
                url, admission.catalog, RuntimeRef.model_validate(admission.catalog["admission_ref"])
            )
        return admission


def _publish_document(journal, materials, url, outcome, number, position):
    sources, documents, _ = freeze_sources(
        journal.repo,
        journal.project,
        dict(material=dict(reported_sources=[])),
        {number: dict(url=url, label=url)},
        [(None, dict(sources=[dict(reported_url=url, acquisition=outcome)]))],
        [],
    )
    source = sources[0]
    if not source.document:
        return None
    record_key = f"material-admission:{position}"
    catalog = source.model_dump(mode="json")
    journal.put(
        record_key,
        dict(
            url=url,
            record_key=record_key,
            source=catalog,
            sha256=documents[0].sha256,
            shared_input_ref=materials.shared_ref.model_dump(mode="json"),
        ),
    )
    return load_admission(journal, journal.get(record_key))


def admit_report(journal, materials, child, title, source_map, *, delivery_contract=None):
    prior = list(entries(journal))
    ref = child.ref("result").model_dump(mode="json")
    from .report_navigation import KEY

    existing = next(
        (
            row
            for row in prior
            if row["source"].get("report_ref") == ref and row["source"].get(KEY) == delivery_contract
        ),
        None,
    )
    if existing:
        return load_admission(journal, existing)
    index = 1 + max(
        (
            int(row["source"]["source_id"][1:])
            for row in prior
            if row["source"].get("kind") == "research_report"
        ),
        default=0,
    )
    record_key = f"material-admission:{sum(1 for _ in own_entries(journal))}"
    source = dict(
        source_id=f"X{index}",
        title=title,
        kind="research_report",
        report_ref=ref,
        reported_source_map=source_map,
    )
    if delivery_contract is not None:
        from .report_navigation import KEY, validate

        source[KEY] = validate(delivery_contract)
    journal.put(
        record_key,
        dict(
            url=None,
            record_key=record_key,
            source=source,
            sha256=child.get("result")["report_text_blob"]["sha256"],
            shared_input_ref=materials.shared_ref.model_dump(mode="json"),
        ),
    )
    return load_admission(journal, journal.get(record_key))
