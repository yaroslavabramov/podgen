"""One scoped chunk scan with independent dense, lexical and exact rankings."""

import json

from podgen.retrieval import RetrievalUnavailable
from podgen.retrieval.chunks import Chunk
from podgen.retrieval.lexical import TOKEN, words

DISTANCE = "embedding <=> question.embedding_query"
LEXICAL_QUERY = "CASE language WHEN 'en' THEN question.en WHEN 'ru' THEN question.ru ELSE question.other END"
PHRASE_MATCH = "strpos(' '||phrase_text||' ',:phrase)>0"
ENTITIES = "CAST(:entities AS text[])"

BRANCHES = {
    "dense": DISTANCE,
    "lexical": f"CASE WHEN lexical @@ {LEXICAL_QUERY} THEN ts_rank_cd(lexical,{LEXICAL_QUERY}) END",
    "exact": (
        f"CASE WHEN {PHRASE_MATCH} OR exact_terms && {ENTITIES} THEN "
        f"({PHRASE_MATCH})::int + (SELECT count(*)::float FROM unnest({ENTITIES}) AS e(term) "
        f"WHERE e.term=ANY(exact_terms))/GREATEST(cardinality({ENTITIES}),1) END"
    ),
}


def _selection(name, group_exact):
    if not group_exact:
        order = ("dense_value" if name == "dense" else f"{name}_value DESC") + ",source_id,start_offset"
        score = "1-dense_value" if name == "dense" else f"{name}_value"
        return f"""SELECT '{name}' AS branch,row_number() OVER (ORDER BY {order}) AS position,
                   source_id,start_offset,end_offset,{score} AS score
                   FROM (SELECT * FROM scored WHERE {name}_value IS NOT NULL
                         ORDER BY {order} LIMIT :limit) ranked"""

    # Score each branch independently. All exact copies are aliases, but only
    # matching copies contribute to the tie breakers for the capped hash set.
    score = "1-dense_value" if name == "dense" else f"{name}_value"
    values = f"(SELECT source_id,start_offset,end_offset,passage_sha256,{score} AS score FROM scored)"
    order = """max(score) DESC,min(source_id) FILTER (WHERE score IS NOT NULL),
               min(start_offset) FILTER (WHERE score IS NOT NULL),passage_sha256"""
    # A boolean subquery avoids repeated corpus scans with stale statistics.
    # The empty sentinel keeps missing fingerprints visible to validation.
    return f"""SELECT '{name}' AS branch,row_number() OVER (ORDER BY {order}) AS position,
               passage_sha256,max(score) AS score,
               jsonb_agg(jsonb_build_object('source_id',source_id,'start',start_offset,'end',end_offset)
                         ORDER BY source_id,start_offset,end_offset) AS aliases
        FROM {values} members
        WHERE (COALESCE(passage_sha256,'') IN (
            SELECT COALESCE(passage_sha256,'') FROM {values} matching WHERE score IS NOT NULL
            GROUP BY passage_sha256 ORDER BY {order} LIMIT :limit
        )) IS TRUE
        GROUP BY passage_sha256"""


def _statement(index, group_exact):
    scores = ",".join(f"{expr} AS {name}_value" for name, expr in BRANCHES.items())
    branches = " UNION ALL ".join(_selection(name, group_exact) for name in BRANCHES)
    # Parse once per supported configuration, even with a generic plan. Matching
    # and ranking select the same tsquery for each passage's stored language.
    return (
        index.permitted()
        + f""", question AS MATERIALIZED (
        SELECT websearch_to_tsquery('english'::regconfig,:lexical_query) AS en,
               websearch_to_tsquery('russian'::regconfig,:lexical_query) AS ru,
               websearch_to_tsquery('simple'::regconfig,:lexical_query) AS other,
               CAST(:vector AS vector) AS embedding_query
    ), scored AS MATERIALIZED (
        SELECT source_id,start_offset,end_offset,passage_sha256,{scores}
        FROM question CROSS JOIN permitted
    ) SELECT * FROM ({branches}) ranked"""
    )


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
    result = {name: [] for name in BRANCHES}
    rows = index.access.select(_statement(index, group_exact), params)
    # Preserve each branch's explicit order even when joined to an access decision.
    for row in sorted(rows, key=lambda row: row["position"]):
        candidate = (
            _grouped_candidate(row)
            if group_exact
            else (Chunk(row["source_id"], row["start_offset"], row["end_offset"]), float(row["score"]))
        )
        result[row["branch"]].append(candidate)
    return result
