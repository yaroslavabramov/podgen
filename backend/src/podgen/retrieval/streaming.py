"""Persistent passage searches with shared access, result versions and reading pages."""

from collections import OrderedDict, defaultdict
from itertools import islice

import numpy as np

from podgen.domain.canonical import digest
from podgen.persistence.source_reading import read_sources

from . import QueryRejected, RetrievalUnavailable
from .assets import cache_root
from .config import diverse, validate
from .lexical import words
from .onnx_models import models
from .preview import page


def revision(documents, count=None):
    # A saved page may predate the admission of additional documents.
    return digest(sorted([key, doc.digest] for key, doc in islice(documents.items(), count)))


class StreamingSearch:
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
            return
        self._prepare()

    def _prepare(self):
        from .streaming_build import refresh

        current = revision(self.documents)
        if getattr(self, "revision", None) != current:
            refresh(self)
            self.revision = current
            self.results.clear()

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
        ranking = getattr(args, "ranking", "hybrid")
        if not args.query.strip() and ranking == "hybrid":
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
            raise QueryRejected("supply_a_search_query_up_to_1000_characters")
        if self._deferred:
            try:
                self._prepare()
            except ImportError as error:
                raise RetrievalUnavailable("source_search_dependencies_missing") from error
            self._deferred = False
        request = dict(
            query=args.query,
            within=args.within,
            ranking=ranking,
            revision=self.revision,
            document_count=len(self.documents),
        )
        if diverse(self.profile):
            request["retrieval_policy"] = self.profile["retrieval_policy"]
        key = getattr(args, "result_version", None) or digest(request)
        if getattr(args, "result_version", None):
            rows = self.index.result_version(key, request, self.documents)
        else:
            rows = self.index.result(key, request)
            if rows is None:
                rows = self.index.result(key, request, self._rank(args.query, allowed, ranking))
        self.results[(ranking, args.query, args.within)] = rows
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
            ),
            result_version=key,
            result_scope="ranked_candidates",
            returned_candidates=len(rows),
        )
        return result

    def _scope(self, within):
        if within is None:
            return set(self.documents)
        if within in self.documents:
            return {within}
        if within in self.cards:
            return {key for key, _, _ in self.cards[within]}
        raise QueryRejected("unknown_source_or_material")

    def diagnostics(self, args):
        ranking = getattr(args, "ranking", "hybrid")
        return dict(
            retrieval_profile=self.profile,
            ranking=ranking,
            query=args.query,
            within=args.within,
            ranked=self.results.get((ranking, args.query, args.within), []),
        )

    def _rank(self, query, allowed, ranking):
        grouping = diverse(self.profile)
        candidates = self._keywords if ranking == "bm25" else self._hybrid
        rows = []
        for chunk, members, details in candidates(query, allowed, grouping):
            row = dict(
                rank=len(rows) + 1,
                source_id=chunk.source_id,
                start=chunk.start,
                end=chunk.end,
                read_start=max(0, chunk.start - 200),
                **details,
            )
            if grouping:
                row["aliases"] = [dict(source_id=a.source_id, start=a.start, end=a.end) for a in members]
            rows.append(row)
        if grouping:
            from .diversity import group

            return group(rows, self.documents)
        return rows

    def _members(self, candidate, allowed, grouping):
        members = candidate[2] if grouping else (candidate[0],)
        if candidate[0] not in members or any(not self._valid_chunk(member, allowed) for member in members):
            raise RetrievalUnavailable("source_search_index_selector_mismatch")
        return members

    def _keywords(self, query, allowed, grouping):
        hits = self.index.keywords(query, allowed, self.profile["candidate_pool"], group_exact=grouping)
        for position, hit in enumerate(hits, 1):
            yield (
                hit[0],
                self._members(hit, allowed, grouping),
                dict(scores=dict(bm25=round(hit[1], 8)), branch_ranks=dict(bm25=position)),
            )

    def _hybrid(self, query, allowed, grouping):
        branches = self.index.candidates(
            query,
            self.models.query(query),
            allowed,
            self.profile["candidate_pool"],
            **({"group_exact": True} if grouping else {}),
        )
        reciprocal = defaultdict(float)
        diagnostics = defaultdict(dict)
        branch_ranks = defaultdict(dict)
        aliases = {}
        for name, branch in branches.items():
            for position, candidate in enumerate(branch, 1):
                chunk, score = candidate[:2]
                aliases[chunk] = self._members(candidate, allowed, grouping)
                reciprocal[chunk] += 1 / (60 + position)
                diagnostics[chunk][name] = float(score)
                branch_ranks[chunk][name] = position
        candidates = sorted(reciprocal, key=lambda chunk: (-reciprocal[chunk], chunk.source_id, chunk.start))
        fusion_ranks = {chunk: rank for rank, chunk in enumerate(candidates, 1)}
        with read_sources([self.documents[c.source_id] for c in candidates]):
            texts = [self.documents[c.source_id].text[c.start : c.end] for c in candidates]
        relevance = self.models.rerank(query, texts)
        if len(relevance) != len(candidates) or not np.isfinite(relevance).all():
            raise RetrievalUnavailable("source_search_reranker_shape_mismatch")
        ranked = sorted(
            zip(candidates, texts, relevance, strict=True),
            key=lambda row: (-row[2], -reciprocal[row[0]], row[0].source_id, row[0].start),
        )
        for chunk, _text, score in ranked:
            scores = {key: round(value, 8) for key, value in diagnostics[chunk].items()}
            scores.update(reranker=round(float(score), 8), rrf=round(reciprocal[chunk], 8))
            yield (
                chunk,
                aliases[chunk],
                dict(scores=scores, branch_ranks=branch_ranks[chunk], fusion_rank=fusion_ranks[chunk]),
            )
