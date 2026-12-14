from calls import call
from cases import questions
from pool import all_texts, panel


def scored(conn, i, model, ids, live):
    texts = all_texts()
    body = {
        "model": model,
        "query": questions[i],
        "documents": [texts[n] for n in ids],
        "truncation": False,
    }
    result = call(conn, "rerank", body, model, live=live)
    assert sorted(row["index"] for row in result["data"]) == list(range(len(ids)))
    return [(ids[row["index"]], row["relevance_score"]) for row in result["data"]]


def rerank(conn, i, model, live=False):
    return [j for j, _ in scored(conn, i, model, panel(i), live)]


def original(conn, live=False):
    """Only the actual seventeen passages, without the two survey controls."""
    return scored(conn, 16, "rerank-3", panel(16)[:-2], live)
