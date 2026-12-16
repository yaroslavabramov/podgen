"""Allocate run-local source and report identities under the writing lock."""

from podgen.domain.contracts.common import RuntimeRef

from .admission_reads import from_binding
from .sources import freeze_sources


class DocumentAdmissions:
    """Allocate gapless record positions and source IDs under the writing run lock."""

    def __init__(self, journal, materials, *, aliases=False):
        self.journal, self.materials = journal, materials
        self.aliases = aliases
        self.catalog = journal.catalog.open()
        self.number = max((int(s.source_id[1:]) for s in materials.packet.sources), default=0)
        self.known = {}
        for name, (ref, source) in self.catalog.sources.items():
            if name.startswith("S"):
                self.number = max(self.number, int(name[1:]))
                self.register(source["reported_url"], source, ref)

    def register(self, url, source, ref):
        self.known.setdefault(url, ref)
        if self.aliases and source.get("resolved_url"):
            from podgen.research.hosted.corpus_acquisition import canonical_url

            if resolved := canonical_url(source["resolved_url"]):
                self.known.setdefault(resolved, ref)

    def load(self, urls):
        """Reauthorize matching references after downloads, once per unique source."""
        refs = list(dict.fromkeys(self.known[url] for url in urls if url in self.known))
        return self.catalog.verified(refs) if refs else {}

    def admit(self, url, outcome):
        if url in self.known:
            return self.load([url])[self.known[url]]
        admission = _publish_document(self.journal, self.materials, url, outcome, self.number + 1)
        if admission:
            self.number += 1
            self.register(
                url, admission.catalog, RuntimeRef.model_validate(admission.catalog["admission_ref"])
            )
        return admission


def _publish_document(journal, materials, url, outcome, number):
    sources, documents, bindings = freeze_sources(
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
    return _publish(
        journal,
        materials,
        source.model_dump(mode="json"),
        documents[0].sha256,
        bindings[source.document]["blob"],
        url,
    )


def _publish(journal, materials, source, sha256, binding, url=None):
    catalog = journal.catalog.open()
    record = dict(
        url=url,
        record_key=f"material-admission:{catalog.position}",
        source=source,
        sha256=sha256,
        shared_input_ref=materials.shared_ref.model_dump(mode="json"),
    )
    # freeze_sources has already verified the exact document bytes and representation.
    # A new report must be readable before it can occupy a durable position.
    admission = from_binding(journal, record, binding)
    if source.get("kind") == "research_report":
        admission.verify()
    journal.put(record["record_key"], record)
    catalog.appended(journal.ref(record["record_key"]), admission)
    return admission


def admit_report(journal, materials, child, title, source_map, *, delivery_contract=None, result=None):
    from .report_navigation import KEY, validate

    catalog = journal.catalog.open()
    ref = child.ref("result").model_dump(mode="json")
    index = 1
    for name, (saved, value) in catalog.sources.items():
        if value.get("kind") != "research_report":
            continue
        if value["report_ref"] == ref and value.get(KEY) == delivery_contract:
            return catalog.verified([saved])[saved]
        index = max(index, int(name[1:]) + 1)
    binding = (result if result is not None else child.get("result"))["report_text_blob"]
    source = dict(
        source_id=f"X{index}",
        title=title,
        kind="research_report",
        report_ref=ref,
        reported_source_map=source_map,
    )
    if delivery_contract is not None:
        source[KEY] = validate(delivery_contract)
    return _publish(journal, materials, source, binding["sha256"], binding)
