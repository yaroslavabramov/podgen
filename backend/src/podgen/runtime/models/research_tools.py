"""Operational research navigation, durable material handoffs."""

from uuid import uuid5

from podgen.domain.errors import Conflict, ContractError
from podgen.writing.research_materials.runtime_tools import REPORT_SELECTION_STAGES

from . import reading_view, research_history_view
from .research_history_view import text_page

CATALOG_PAGE = 6


class ResearchTools:
    def __init__(
        self,
        journal,
        root,
        corpus,
        history,
        guard,
        *,
        anchored=False,
        fact_navigation=False,
    ):
        self.journal, self.root, self.corpus = journal, root, corpus
        self.history, self.guard = history, guard
        self.anchored = anchored
        from podgen.research.materials.orders import policy

        self.research_request_policy = policy(journal.manifest(root["run_id"])) if anchored else None
        self.fact_navigation = fact_navigation
        self.last_search_delivery = None

    @property
    def last_search_diagnostics(self):
        return self.corpus.last_search_diagnostics

    def model_result(self, name, result):
        if name == "request_research":
            from podgen.research.materials.report_contract import model_result

            return model_result(result)
        if self.fact_navigation and name == "request_source":
            from .fact_navigation import source_result

            return source_result(result)
        return result

    def execute_guarded(self, name, args, *, guard, **options):
        # Only the local source reader provides the action check. Acquisition,
        # history and unresolved tools retain the ordinary guard.
        if name in ("read_source", "read_material", "search_sources") and hasattr(
            self.corpus, "execute_guarded"
        ):
            return self.execute(name, args, source_guard=guard, **options)
        guard()
        return self.execute(name, args, **options)

    def execute(self, name, args, *, read_id, source_guard=None, **options):
        self.last_search_delivery = None
        index = int(read_id[1:]) - 1
        if name in {"request_source", "request_research"}:
            resolver = self.corpus.material_resolver
            if resolver is None:
                return dict(error="source_acquisition_not_configured")
            if name == "request_research" and self.anchored:
                from .research_binding import bind

                try:
                    args = bind(self.journal, self.root, args, request_policy=self.research_request_policy)
                except ContractError as error:
                    return dict(error=str(error))
            resolution = resolver.resolve(
                name,
                args,
                operation_id=uuid5(self.root["invocation_id"], f"material-request:{index}"),
                run_id=self.root["run_id"],
                guard=self.guard,
            )
            if resolution.admissions:
                self.accept_catalog(resolution.admissions)
            return resolution.result
        if name == "select_research_result":
            if self.root["stage"] not in REPORT_SELECTION_STAGES:
                return dict(error="research_selection_requires_planner")
            if args["result_id"] not in self.corpus.supplemental_reports:
                return dict(error="unknown_research_result")
            return dict(
                selected=True, result_id=args["result_id"], delivery="full_report_if_this_plan_is_accepted"
            )
        if name in {"list_sources", "list_research_results", "list_research_sources"}:
            from .research_catalog import citation_page, report_page, source_page

            return {
                "list_sources": source_page,
                "list_research_results": report_page,
                "list_research_sources": citation_page,
            }[name](self.corpus, args)
        if name == "list_work_history":
            offset = args["offset"]
            rows = []
            results = self.history.result_metadata
            for entry in results[offset : offset + CATALOG_PAGE]:
                index = entry.data["call_index"]
                data = self.history.read(entry.reference)["data"]
                row = dict(index=index, tool=data["name"])
                passage = data["result"].get("passage") or data["result"].get("material_passage")
                if passage:
                    row.update(
                        {
                            key: passage[key]
                            for key in ("read_id", "source_id", "material_id")
                            if key in passage
                        }
                    )
                rows.append(row)
            following = offset + len(rows)
            return dict(
                entries=rows,
                total_entries=len(results),
                next_offset=following if following < len(results) else None,
            )
        if name == "read_work_history":
            saved = self.history.for_call("source_tool_result", args["index"])
            if not saved:
                return dict(error="unknown_work_history_entry")
            data = saved[0]["data"]
            visible, _ = reading_view.project(
                data["name"], data["result"], args["index"], research_history_view.PAGE
            )
            text = research_history_view.encoded(
                dict(
                    research_history_view.tool_result(data),
                    result=self.model_result(data["name"], visible),
                )
            )
            page = args["page"]
            first = (page - 1) * research_history_view.PAGE
            if first >= len(text):
                return dict(error="invalid_history_page", retry=dict(args, page=1))
            end = first + research_history_view.PAGE
            return dict(
                index=args["index"],
                text=text[first:end],
                next_page=page + 1 if end < len(text) else None,
            )
        if name == "read_research_result":
            from podgen.writing.research_materials.report_reading import read

            return read(self.corpus, args, read_id, text_page)
        if source_guard is not None:
            result = self.corpus.execute_guarded(name, args, read_id=read_id, guard=source_guard, **options)
        else:
            result = self.corpus.execute(name, args, read_id=read_id, **options)
        if name == "search_sources" and self.fact_navigation:
            from .fact_navigation import annotate

            result, self.last_search_delivery = annotate(result, self.corpus, self.history)
        return result

    def accept_catalog(self, admissions):
        """Only a completed intake can extend the admitted run. A pending order changes nothing."""
        current = self.corpus._materials.runtime_admissions
        if tuple(current) != tuple(admissions[: len(current)]):
            raise Conflict("research_admission_prefix_mismatch")
        added = admissions[len(current) :]
        if not added:
            return
        self.journal.execution.admit_sources(self.root["run_id"], added)
        current.extend(added)
        self.guard()
        for admission in added:
            self.corpus.admit(admission)
        self.corpus.refresh()
