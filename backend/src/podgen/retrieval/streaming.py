"""Persistent full-corpus retrieval with bounded tokenization, inference and result pages."""

from collections import OrderedDict
from itertools import islice

from podgen.domain.canonical import digest

from . import QueryRejected
from .assets import cache_root
from .config import diverse, validate
from .hybrid import HybridSearch
from .lexical import words
from .onnx_models import models
from .preview import page


def revision(documents, count=None):
    # A saved page may predate the admission of additional documents.
    return digest(sorted([key, doc.digest] for key, doc in islice(documents.items(), count)))


class StreamingSearch(HybridSearch):
    def __init__(self, documents, cards, profile, *, index, network=None, defer_indexing=False):
        self.profile = validate(profile)
        self.documents, self.cards, self.index = documents, cards, index
        self._models = network
        self.results = OrderedDict()
        self._deferred = defer_indexing
        self.refresh()

    @property
    def models(self):
        if self._models is None:
            self._models = models(str(cache_root()))
        return self._models

    def refresh(self):
        if self._deferred:
            # Reading text and listing sources still require the complete live
            # withdrawal check, even when the writer never asks for a ranking.
            self.index.access.source_hashes.update(doc.digest for doc in self.documents.values())
            return
        self._prepare()

    def _prepare(self):
        from .streaming_build import refresh

        current = revision(self.documents)
        if getattr(self, "revision", None) != current:
            refresh(self)
            self.revision = current
            self.results.clear()
        # New sources may refer to the same text. Only ranking pages depend
        # on the scope, so record that dependency once per corpus update.
        self.index.refresh_dependencies()

    def _valid_chunk(self, chunk, allowed):
        return chunk.source_id in allowed and 0 <= chunk.start < chunk.end <= len(
            self.documents[chunk.source_id].text
        )

    def search(self, args):
        # A ranked lookup checks current access in the result transaction itself.
        # Even a rejected question or metadata-only page must be authorized.
        try:
            allowed = self._scope(args.within)
        except QueryRejected:
            self.index.check_access()
            raise
        if not args.query.strip():
            self.index.check_access()
            if args.within in self.cards:
                rows = [
                    dict(source_id=key, start=a, end=b, read_start=a) for key, a, b in self.cards[args.within]
                ]
                return page(rows, self.documents, "", args.offset, self.profile)
            selected = islice(
                (key for key in self.documents if key in allowed),
                args.offset,
                args.offset + self.profile["page_hits"],
            )
            sources = [
                dict(
                    source_id=key,
                    title_preview=self.documents[key].title[:96],
                    length=len(self.documents[key].text),
                )
                for key in selected
            ]
            following = args.offset + len(sources)
            return dict(
                sources=sources,
                total_hits=len(allowed),
                next_offset=following if following < len(allowed) else None,
            )
        if len(args.query) > 1000 or not words(args.query):
            self.index.check_access()
            raise QueryRejected("supply_a_search_question_up_to_1000_characters")
        if self._deferred:
            try:
                self._prepare()
            except ImportError as error:
                from . import RetrievalUnavailable

                raise RetrievalUnavailable("source_search_dependencies_missing") from error
            self._deferred = False
        request = dict(
            query=args.query, within=args.within, revision=self.revision, document_count=len(self.documents)
        )
        if diverse(self.profile):
            request["retrieval_policy"] = self.profile["retrieval_policy"]
        key = getattr(args, "result_version", None) or digest(request)
        if getattr(args, "result_version", None):
            rows = self.index.result_version(key, args.query, args.within, self.documents)
        else:
            rows = self.index.result(key, request)
            if rows is None:
                rows = self.index.result(key, request, self._rank(args.query, allowed))
        self.results[(args.query, args.within)] = rows
        while len(self.results) > 32:
            self.results.popitem(last=False)
        if diverse(self.profile):
            return page(
                rows,
                self.documents,
                args.query,
                args.offset,
                self.profile,
                aliases_of=getattr(args, "aliases_of", None),
                within=args.within,
                metadata=dict(
                    result_version=key, result_scope="ranked_candidates", returned_candidates=len(rows)
                ),
            )
        result = dict(
            page(
                rows,
                self.documents,
                args.query,
                args.offset,
                self.profile,
                aliases_of=getattr(args, "aliases_of", None),
                within=args.within,
            ),
            result_version=key,
            result_scope="ranked_candidates",
            returned_candidates=len(rows),
        )
        return result
