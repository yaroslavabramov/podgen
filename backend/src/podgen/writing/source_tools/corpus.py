"""Execute model tools over a bound catalog, with optional indexed retrieval."""

from pydantic import ValidationError

from podgen.domain.errors import ContractError
from podgen.writing.source_arguments import METHODS, Read
from podgen.writing.source_catalog import SourceCatalog

from .reading import PAGE_CHARS, read_source
from .search import search


class SourceCorpus(SourceCatalog):
    def __init__(self, materials, *, retrieval=None, index=None, fact_input_mode=None, defer_indexing=False):
        super().__init__(materials, fact_input_mode=fact_input_mode)
        self.retrieval = None
        self.last_search_diagnostics = None
        if retrieval is not None:
            from podgen.retrieval.hybrid import HybridSearch

            if index is None:
                raise ContractError("source_search_index_required")
            if retrieval.get("version") == "hybrid-local/2":
                from podgen.retrieval.streaming import StreamingSearch

                if index.access.run_id is None:
                    index.access.admission_references.extend(
                        row.reference for row in getattr(materials, "runtime_admissions", ())
                    )
                self.retrieval = StreamingSearch(
                    self.documents, self.cards, retrieval, index=index, defer_indexing=defer_indexing
                )
            else:
                self.retrieval = HybridSearch(self.documents, self.cards, retrieval, index=index)

    def admit(self, admission):
        self._include(admission)
        if self.retrieval is not None and self.retrieval.index.access.run_id is None:
            if admission.reference not in self.retrieval.index.access.admission_references:
                self.retrieval.index.access.admission_references.append(admission.reference)

    def refresh(self):
        if self.retrieval is not None:
            self.retrieval.refresh()

    def bind_execution(self, store, run_id):
        self._execution = (store, run_id)

    def _bound_index(self):
        if self._execution is None or self.retrieval is None:
            return None
        index = self.retrieval.index
        store, run_id = self._execution
        return index if index.journal.execution is store and index.access.run_id == run_id else None

    def _tool_scope(self, name, arguments):
        from contextlib import nullcontext
        from itertools import chain

        from podgen.persistence.read_authorization import read_operation
        from podgen.persistence.source_reading import read_sources

        if name == "search_sources" and self.retrieval is not None:
            # Inference must run outside any read snapshot.
            return nullcontext()
        if name in ("read_source", "read_material"):
            if self.retrieval is not None:
                index = self._bound_index()
                if index is not None:
                    source_id = (
                        arguments.get("source_id")
                        if name == "read_source" and isinstance(arguments, dict)
                        else None
                    )
                    doc = self.documents.get(source_id) if isinstance(source_id, str) else None
                    return index.read_scope([doc.text] if doc is not None else [])
                self.retrieval.index.check_access()
            if self._execution is not None:
                store, _ = self._execution
                return read_operation(store.repo)
        return read_sources(chain(self.documents.values(), getattr(self._materials, "documents", ())))

    def execute_guarded(self, name, arguments, *, guard, **options):
        prepare = getattr(guard, "prepare_tool", None)
        if self._execution is not None and prepare is not None:
            prepare(*self._execution)
        else:
            guard()
        return self.execute(name, arguments, **options)

    def execute(self, name, arguments, *, read_id, max_read_chars=PAGE_CHARS, default_read_chars=PAGE_CHARS):
        with self._tool_scope(name, arguments):
            # A bound search checks the same action before looking up results or
            # starting inference. Always check the return, even for invalid arguments.
            if name != "search_sources" or self._bound_index() is None:
                self._authorize_materials()
            result = self._execute(
                name,
                arguments,
                read_id=read_id,
                max_read_chars=max_read_chars,
                default_read_chars=default_read_chars,
            )
            self._authorize_materials()
            return result

    def _execute(self, name, arguments, *, read_id, max_read_chars, default_read_chars):
        if self.fact_input_mode is not None and name not in {"search_sources", "read_source"}:
            return dict(error="unknown_source_tool")
        self.last_search_diagnostics = None
        if name == "read_material" and self.research_materials is not None:
            from podgen.writing.research_materials.tools import read

            return read(
                self,
                arguments,
                read_id=read_id,
                max_read_chars=max_read_chars,
                default_read_chars=default_read_chars,
            )
        if name not in METHODS:
            return {"error": "unknown_source_tool"}
        try:
            model = METHODS[name][0]
            if name == "search_sources" and self.retrieval is not None:
                from podgen.writing.retrieval_policy import search_model

                profile = self.retrieval.profile
                model = search_model(
                    persistent=profile["version"] == "hybrid-local/2",
                    policy=profile.get("retrieval_policy"),
                )
            args = model.model_validate(arguments)
        except ValidationError as error:
            return {
                "error": "invalid_source_tool_arguments",
                "details": error.errors(include_input=False, include_url=False),
            }
        if isinstance(args, Read):
            doc = self.documents.get(args.source_id)
            if doc is None:
                if self.research_materials is not None and args.source_id in self.research_sources:
                    return dict(
                        error="source_not_readable",
                        source_id=args.source_id,
                        status=self.research_sources[args.source_id].status,
                    )
                return {"error": "unknown_source_id"}
            return read_source(doc, args, read_id, max_read_chars, default_read_chars)
        if self.retrieval is not None:
            from podgen.retrieval import QueryRejected

            try:
                result = self.retrieval.search(args)
                self.last_search_diagnostics = self.retrieval.diagnostics(args)
                return result
            except QueryRejected as error:
                return dict(error=str(error))
        return search(self.documents, self.cards, args)
