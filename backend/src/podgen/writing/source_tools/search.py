"""Rank literal source-language hits, preserving offsets across whitespace and OCR line wraps."""

import re
from collections import Counter
from itertools import pairwise

PAGE_HITS = 6
# One preview line per nearby group of matches; read_source supplies the uncropped evidence.
NEIGHBORHOOD = 160


def _pattern(word):
    # Many scanned books hyphenate mid-word across physical lines.
    return r"(?:-\s*\n\s*)?".join(map(re.escape, word))


def occurrences(text, terms):
    """Prefer exact phrases then compact groups of distinct terms; keep pagination deterministic."""
    # The unindexed reader also receives lazy, checksum-verified admissions.
    # Materialize only the document being searched, inside the caller's authorized read.
    text = str(text)
    expr = re.compile(r"\b(?:" + "|".join(_pattern(term) for term in terms) + r")\b", re.I)
    hits = [(m.start(), m.end(), re.sub(r"-\s*\n\s*", "", m[0]).casefold()) for m in expr.finditer(text)]
    right = 0
    counts = Counter()
    candidates = []
    for i, (pos, finish, token) in enumerate(hits):
        while right < len(hits) and hits[right][0] < pos + NEIGHBORHOOD:
            counts[hits[right][2]] += 1
            right += 1
        phrase = hits[i : i + len(terms)]
        exact = [v[2] for v in phrase] == terms and all(
            not re.search(r"\w", text[left[1] : following[0]]) for left, following in pairwise(phrase)
        )
        candidates.append(((int(exact), len(counts)), pos, finish))
        counts[token] -= 1
        if not counts[token]:
            del counts[token]
    # Avoid flooding a page with nearby words from the same passage.
    occupied = set()
    for score, pos, finish in sorted(candidates, key=lambda hit: (-hit[0][0], -hit[0][1], hit[1])):
        bucket = pos // NEIGHBORHOOD
        if bucket not in occupied:
            occupied.add(bucket)
            yield score, pos, finish


def search(documents, cards, args):
    if args.within in cards:
        spans = cards[args.within]
        if not args.query.strip():
            return _hits(documents, spans, args.offset)
        # A nonempty query can search beyond the original excerpts.
        keys = list(dict.fromkeys(key for key, _, _ in spans))
    elif args.within is None:
        keys = list(documents)
    elif args.within in documents:
        keys = [args.within]
    else:
        return {"error": "unknown_source_or_material"}

    if not args.query.strip():
        selected = page(keys, args.offset, "sources")
        selected["sources"] = [
            dict(source_id=key, source=documents[key].title, length=len(documents[key].text))
            for key in selected["sources"]
        ]
        return selected

    terms = re.findall(r"\w+", args.query.casefold())
    if not terms or len(terms) > 24 or len(args.query) > 300:
        return {"error": "supply_up_to_24_search_words_and_300_characters"}
    ranked = [
        (score, key, pos, end) for key in keys for score, pos, end in occurrences(documents[key].text, terms)
    ]
    ranked.sort(key=lambda v: (-v[0][0], -v[0][1], v[1], v[2]))
    return _hits(documents, [(key, pos, end) for _, key, pos, end in ranked], args.offset)


def _hits(documents, spans, offset):
    selected = page(spans, offset, "hits")
    hits = []
    for key, start, end in selected["hits"]:
        doc = documents[key]
        if end is None:
            end = len(doc.text)
        hits.append(
            dict(
                source_id=key,
                source=doc.title,
                start=start,
                end=end,
                read_start=max(0, start - 450),
                preview=doc.text[max(0, start - 50) : min(start + 200, end + 145)],
            )
        )
    selected["hits"] = hits
    return selected


def page(rows, offset, key):
    next_offset = offset + PAGE_HITS
    return {key: rows[offset:next_offset], "next_offset": next_offset if next_offset < len(rows) else None}
