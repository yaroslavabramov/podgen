"""Shared exhaustive branches; a versioned policy groups exact text before caps."""

import json

from sqlalchemy.exc import SQLAlchemyError

from podgen.persistence.database import query
from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.chunks import Chunk
from podgen.retrieval.lexical import TOKEN, words

CONFIG = "CASE language WHEN 'en' THEN 'english'::regconfig WHEN 'ru' THEN 'russian'::regconfig ELSE 'simple'::regconfig END"
DISTANCE = "embedding <=> CAST(:vector AS vector)"
LEXICAL_QUERY = f"websearch_to_tsquery({CONFIG},:lexical_query)"
PHRASE_MATCH = "strpos(' '||phrase_text||' ',:phrase)>0"
ENTITIES = "CAST(:entities AS text[])"

BRANCHES = {
    "dense": (f"1-({DISTANCE})", None),
    "lexical": (f"ts_rank_cd(lexical,{LEXICAL_QUERY})", f"lexical @@ {LEXICAL_QUERY}"),
    "exact": (
        f"({PHRASE_MATCH})::int + (SELECT count(*)::float FROM unnest({ENTITIES}) AS e(term) "
        f"WHERE e.term=ANY(exact_terms))/GREATEST(cardinality({ENTITIES}),1)",
        f"{PHRASE_MATCH} OR exact_terms && {ENTITIES}",
    ),
}


def _selection(name, group_exact):
    score, match = BRANCHES[name]
    if not group_exact:
        where = f" WHERE {match}" if match else ""
        order = DISTANCE if name == "dense" else "score DESC"
        return (
            f"SELECT source_id,start_offset,end_offset,{score} AS score FROM permitted{where} "
            f"ORDER BY {order},source_id,start_offset LIMIT :limit"
        )

    # Read permitted chunks once. Keep just the coordinates, hash and score.
    # Only matches determine rank, but every permitted copy is an alias.
    ranked = f"CASE WHEN {match} THEN {score} END" if match else score
    order = """max(score) DESC,min(source_id) FILTER (WHERE score IS NOT NULL),
               min(start_offset) FILTER (WHERE score IS NOT NULL),passage_sha256"""
    # Keep the capped hash set as a boolean subquery. A join with stale
    # statistics can rescan the entire spilled corpus once per selected hash.
    # The empty sentinel keeps missing fingerprints visible to validation.
    return f""", scored AS MATERIALIZED (
            SELECT source_id,start_offset,end_offset,passage_sha256,{ranked} AS score
            FROM permitted
        )
        SELECT passage_sha256,max(score) AS score,
               jsonb_agg(jsonb_build_object('source_id',source_id,'start',start_offset,'end',end_offset)
                         ORDER BY source_id,start_offset,end_offset) AS aliases
        FROM scored
        WHERE (COALESCE(passage_sha256,'') IN (
            SELECT COALESCE(passage_sha256,'') FROM scored WHERE score IS NOT NULL
            GROUP BY passage_sha256 ORDER BY {order} LIMIT :limit
        )) IS TRUE
        GROUP BY passage_sha256 ORDER BY {order}"""


def _grouped_candidate(row):
    if row["passage_sha256"] is None:
        raise RetrievalUnavailable("source_search_passage_fingerprint_missing")
    aliases = tuple(Chunk(**alias) for alias in row["aliases"])
    return aliases[0], float(row["score"]), aliases


def candidates(index, text, vector, allowed, limit, *, group_exact):
    tokens = words(text)
    params = dict(
        index.params,
        scope=sorted(allowed),
        vector=json.dumps(vector.tolist()),
        limit=limit,
        lexical_query=" OR ".join('"' + word + '"' for word in tokens),
        phrase=" " + " ".join(tokens) + " ",
        entities=sorted(
            {
                word.casefold()
                for word in TOKEN.findall(text)
                if any(c.isdigit() for c in word) or word[0].isupper()
            }
        ),
    )
    result = {}
    try:
        with index.access.transaction() as (tx, _):
            permitted = index.permitted()
            for name in BRANCHES:
                rows = query(tx, permitted + _selection(name, group_exact), **params).mappings()
                if group_exact:
                    result[name] = [_grouped_candidate(row) for row in rows]
                else:
                    result[name] = [
                        (Chunk(row["source_id"], row["start_offset"], row["end_offset"]), float(row["score"]))
                        for row in rows
                    ]
        return result
    except SQLAlchemyError as error:
        raise RetrievalUnavailable("source_search_index_unavailable") from error
