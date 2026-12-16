"""Durable, run-scoped document acquisition inside an unfinished editorial check."""

from podgen.research.hosted.corpus_acquisition import CorpusAcquisition
from podgen.research.hosted.journal import ResearchJournal
from podgen.sources.acquisition.service import acquire_source
from podgen.sources.material_requests import MaterialResolution

from .admission_reads import entries


class ResearchMaterialResolver:
    def __init__(
        self,
        journal,
        materials,
        *,
        acquire=acquire_source,
        parent_run_ids=(),
        report_delivery=None,
        research_backend=None,
    ):
        from podgen.research.line.pinning import validate as validate_backend

        from .report_navigation import validate

        self.report_delivery = validate(report_delivery)
        self.research_backend = validate_backend(research_backend)
        self.journal, self.materials, self.acquire = journal, materials, acquire
        self.parent_run_ids = tuple(parent_run_ids)
        self.preparation = getattr(materials, "preparation", None)
        if self.preparation is None:
            self.preparation = journal.repo.get_runtime(journal.project, materials.shared_ref)["preparation"]
        config = self.preparation.get("acquisition")
        self.config = CorpusAcquisition.model_validate(config) if config else None

    def store(self, run_id):
        return ResearchJournal(self.journal.repo, self.journal.project, run_id)

    def restore(self, *, run_id, guard):
        return self.additions(run_id=run_id, previous=(), guard=guard)

    def additions(self, *, run_id, previous, guard):
        """Read only records after an authorized, gapless prefix of admission references."""
        from .inheritance import restore

        guard()
        return restore(
            self.journal, run_id, self.materials, parent_run_ids=self.parent_run_ids, previous=previous
        )

    def resolve(self, name, arguments, *, operation_id, run_id, guard):
        """Completed research returns the whole catalog. A source request can return one page."""
        guard()
        if self.config is None:
            return MaterialResolution(dict(error="source_acquisition_not_configured"))
        store = self.store(run_id)
        from .inheritance import freeze

        freeze(self.journal, store, self.materials, guard, self.parent_run_ids)
        with store.lock():
            key = "material-request:" + str(operation_id)
            store.put(
                key + ":request",
                dict(
                    name=name,
                    arguments=arguments,
                    shared_input_ref=self.materials.shared_ref.model_dump(mode="json"),
                ),
            )
            if name == "request_research":
                from .order_resolution import resolve

                return resolve(self, store, key, arguments, operation_id, guard)
            if name != "request_source":
                return MaterialResolution(dict(error="unknown_material_request"))
            saved = store.get(key + ":result")
            if saved:
                return MaterialResolution(saved, self.restore(run_id=run_id, guard=guard))
            source_id, url = arguments.get("source_id"), arguments.get("url")
            if bool(source_id) == bool(url):
                return MaterialResolution(dict(error="provide_exactly_one_source_id_or_url"))
            if source_id:
                url = self._url(store, source_id)
                if url is None:
                    return MaterialResolution(dict(error="unknown_source_id"))
            resolution = self.document(store, url, guard)
            if source_id:
                resolution = MaterialResolution(
                    dict(resolution.result, requested_source_id=source_id), resolution.admissions
                )
            if resolution.result.get("status") != "pending":
                store.put(key + ":result", resolution.result)
            return resolution

    def _url(self, store, source_id):
        for source in self.materials.packet.sources:
            if source.source_id == source_id:
                return source.reported_url
        with store.read_operation():
            return next(
                (row["url"] for row in entries(store) if row["source"]["source_id"] == source_id), None
            )

    def retain_links(self, store, urls, guard):
        """Admit reported links without opening the writer, ranking text or claiming a read."""
        with store.lock():
            results = self.documents(store, urls, guard)
            return {url: row.result.get("source_id") for url, row in zip(urls, results, strict=True)}

    def document(self, store, url, guard):
        return self.documents(store, [url], guard)[0]

    def documents(self, store, urls, guard):
        from .documents import resolve_documents

        return resolve_documents(self, store, urls, guard)
