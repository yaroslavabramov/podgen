"""Durable, run-scoped document acquisition inside an unfinished editorial check."""

from podgen.domain.errors import Conflict
from podgen.research.hosted.corpus_acquisition import CorpusAcquisition
from podgen.sources.acquisition.service import acquire_source
from podgen.sources.material_requests import MaterialResolution

from .catalog import MaterialJournal, restore
from .orders import KEY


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
        return MaterialJournal(self.journal, run_id, self.materials, self.parent_run_ids)

    def restore(self, *, run_id, guard):
        guard()
        return restore(self.journal, run_id, self.materials, parent_run_ids=self.parent_run_ids)

    def resolve(self, name, arguments, *, operation_id, run_id, guard):
        """A resolved request hands the complete ordered catalog to the active writer."""
        guard()
        if self.config is None:
            return MaterialResolution(dict(error="source_acquisition_not_configured"))
        store = self.store(run_id)
        key = "material-request:" + str(operation_id)
        request = dict(
            name=name,
            arguments=arguments,
            shared_input_ref=self.materials.shared_ref.model_dump(mode="json"),
        )
        keys = [key + ":request"]
        if name != "request_research" or KEY not in arguments:
            keys.append(key + ":result")
        with store.checkout(guard=guard, keys=keys) as records:
            if key + ":request" not in records:
                store.put(key + ":request", request)
            elif records[key + ":request"] != request:
                raise Conflict("runtime_id_reused_with_different_input")
            saved = records.get(key + ":result")
            if name == "request_research":
                from .order_resolution import resolve

                return resolve(self, store, key, arguments, operation_id, guard, saved)
            if name != "request_source":
                return MaterialResolution(dict(error="unknown_material_request"))
            if saved:
                return MaterialResolution(saved, store.catalog.snapshot(guard))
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
            if resolution.result.get("status") == "resolved":
                return MaterialResolution(resolution.result, store.catalog.snapshot(guard))
            return resolution

    def _url(self, store, source_id):
        for source in self.materials.packet.sources:
            if source.source_id == source_id:
                return source.reported_url
        found = store.catalog.open().sources.get(source_id)
        return found[1].get("reported_url") if found else None

    def retain_links(self, store, urls, guard):
        """Admit reported links without opening the writer, ranking text or claiming a read."""
        with store.checkout(guard=guard):
            results = self.documents(store, urls, guard)
            return {url: row.result.get("source_id") for url, row in zip(urls, results, strict=True)}

    def document(self, store, url, guard):
        return self.documents(store, [url], guard)[0]

    def documents(self, store, urls, guard):
        from .documents import resolve_documents

        return resolve_documents(self, store, urls, guard)
