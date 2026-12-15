"""Allocate run-local source and report identities under the writing lock."""

from podgen.domain.contracts.common import RuntimeRef

from .admission_reads import BATCH, entries, load_admission, load_batch
from .sources import freeze_sources


class DocumentAdmissions:
    """Allocate gapless record positions and source IDs under the writing run lock."""

    def __init__(self, journal, materials, *, aliases=False):
        self.journal, self.materials = journal, materials
        self.aliases = aliases
        self.position = 0
        self.number = max((int(s.source_id[1:]) for s in materials.packet.sources), default=0)
        self.known = {}
        with journal.read_operation():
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
                admitted = load_batch(
                    self.journal,
                    [
                        dict(row, _admission_ref=ref.model_dump(mode="json"))
                        for ref, row in zip(batch, rows, strict=True)
                    ],
                )
                for ref, admission in zip(batch, admitted, strict=True):
                    admission.text.verify()
                    loaded[ref] = admission
            if refs:
                self.journal.repo.authorize_runtime_many(self.journal.project, refs)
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
    return _publish(journal, materials, position, source.model_dump(mode="json"), documents[0].sha256, url)


def _publish(journal, materials, position, source, sha256, url=None):
    record = dict(
        url=url,
        record_key=f"material-admission:{position}",
        source=source,
        sha256=sha256,
        shared_input_ref=materials.shared_ref.model_dump(mode="json"),
    )
    journal.put(record["record_key"], record)
    return load_admission(journal, record)


def admit_report(journal, materials, child, title, source_map, *, delivery_contract=None):
    with journal.read_operation():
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
        report_sha = child.get("result")["report_text_blob"]["sha256"]
    index = 1 + max(
        (
            int(row["source"]["source_id"][1:])
            for row in prior
            if row["source"].get("kind") == "research_report"
        ),
        default=0,
    )
    position = sum(
        RuntimeRef.model_validate(row["_admission_ref"]) == journal.ref(row["record_key"]) for row in prior
    )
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
    return _publish(journal, materials, position, source, report_sha)
