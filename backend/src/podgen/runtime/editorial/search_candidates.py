"""Rank only the completed projections bound to the current run and search scope."""

import json

from podgen.retrieval.chunks import Chunk
from podgen.retrieval.lexical import TOKEN, words

PERMITTED = """SELECT m.source_id, c.*
            FROM unnest(CAST(:labels AS text[]),CAST(:keys AS text[])) AS m(source_id,document_key)
            JOIN source_search_documents d ON d.project_id=:p AND d.document_key=m.document_key
            JOIN source_search_document_chunks c ON c.project_id=d.project_id AND c.document_key=d.document_key
            WHERE d.profile_sha256=:h AND d.completed"""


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
    return f"""SELECT '{name}' AS branch,row_number() OVER (ORDER BY {order}) AS position,
               passage_sha256,max(score) AS score,
               jsonb_agg(jsonb_build_object('source_id',source_id,'start',start_offset,'end',end_offset)
                         ORDER BY source_id,start_offset,end_offset) AS aliases
        FROM {values} members
        WHERE (passage_sha256 IN (
            SELECT passage_sha256 FROM {values} matching WHERE score IS NOT NULL
            GROUP BY passage_sha256 ORDER BY {order} LIMIT :limit
        )) IS TRUE
        GROUP BY passage_sha256"""


def _statement(group_exact):
    scores = ",".join(f"{expr} AS {name}_value" for name, expr in BRANCHES.items())
    branches = " UNION ALL ".join(_selection(name, group_exact) for name in BRANCHES)
    # Parse once per supported configuration, even with a generic plan. Matching
    # and ranking select the same tsquery for each passage's stored language.
    return f"""WITH permitted AS NOT MATERIALIZED ({PERMITTED}), question AS MATERIALIZED (
        SELECT websearch_to_tsquery('english'::regconfig,:lexical_query) AS en,
               websearch_to_tsquery('russian'::regconfig,:lexical_query) AS ru,
               websearch_to_tsquery('simple'::regconfig,:lexical_query) AS other,
               CAST(:vector AS vector) AS embedding_query
    ), scored AS MATERIALIZED (
        SELECT source_id,start_offset,end_offset,passage_sha256,{scores}
        FROM question CROSS JOIN permitted
    ) SELECT * FROM ({branches}) ranked"""


def _grouped_candidate(row):
    aliases = tuple(Chunk(**alias) for alias in row["aliases"])
    return aliases[0], float(row["score"]), aliases


def keywords(index, text, allowed, limit, *, group_exact):
    """Okapi BM25 over retained windows. Keep document frequencies local to the search."""
    # Expand only matching vectors. Keep a null score for nonmatching copies
    # of the same text: the document language can change its stop words.
    sql = f"""WITH permitted AS NOT MATERIALIZED ({PERMITTED}),
    terms AS MATERIALIZED (
        SELECT lang, tsvector_to_array(to_tsvector(cfg,:text)) AS lexemes,
               websearch_to_tsquery(cfg,:query) AS match
        FROM (VALUES ('en','english'::regconfig),('ru','russian'::regconfig),
                     ('other','simple'::regconfig)) AS configs(lang,cfg)
    ), windows AS MATERIALIZED (
        SELECT source_id,start_offset,end_offset,passage_sha256,
               cardinality(string_to_array(phrase_text,' ')) AS len,
               CASE WHEN lexical @@ terms.match THEN lexical END AS matched, terms.lexemes
        FROM permitted
        JOIN terms ON lang = CASE WHEN language IN ('en','ru') THEN language ELSE 'other' END
    ), corpus AS MATERIALIZED (
        SELECT count(*) AS n, avg(len)::float AS avg_len FROM windows
    ), postings AS (
        SELECT source_id,start_offset,end_offset,passage_sha256,len,word.lexeme,
               cardinality(word.positions) AS tf, count(*) OVER (PARTITION BY word.lexeme) AS df
        FROM windows LEFT JOIN LATERAL unnest(matched) AS word ON word.lexeme = ANY(lexemes)
    ), scored AS MATERIALIZED (
        SELECT source_id,start_offset,end_offset,passage_sha256,
               sum(ln((n + 1.0)/(df + 0.5)) * tf * (1 + :k1)
                   / (tf + :k1 * (1 - :b + :b * len / avg_len)) ORDER BY lexeme) AS bm25_value
        FROM postings CROSS JOIN corpus
        GROUP BY source_id,start_offset,end_offset,passage_sha256
    ) {_selection("bm25", group_exact)}"""
    tokens = list(dict.fromkeys(words(text)))
    params = dict(
        index.scope(allowed),
        text=" ".join(tokens),
        query=" OR ".join(f'"{t}"' for t in tokens),
        limit=limit,
        k1=1.2,
        b=0.75,
    )
    return _branches(index.access.select(sql, params), ["bm25"], group_exact)["bm25"]


def hybrid(index, text, vector, allowed, limit, *, group_exact):
    tokens = words(text)
    params = dict(
        index.scope(allowed),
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
    rows = index.access.select(_statement(group_exact), params)
    return _branches(rows, BRANCHES, group_exact)


def _branches(rows, names, group_exact):
    result = {name: [] for name in names}
    # Preserve each branch's explicit order even when joined to an access decision.
    for row in sorted(rows, key=lambda row: row["position"]):
        candidate = (
            _grouped_candidate(row)
            if group_exact
            else (Chunk(row["source_id"], row["start_offset"], row["end_offset"]), float(row["score"]))
        )
        result[row["branch"]].append(candidate)
    return result
