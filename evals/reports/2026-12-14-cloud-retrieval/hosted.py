"""One temporary OpenAI store, deleted along with its trial uploads after the comparison."""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor

from calls import OUT, call, client, encode, key
from cases import corpus, questions


def upload(c, k, text, live):
    filename = "podgen-bench-1214-" + k + ".txt"
    data = text.encode()
    details = {"purpose": "assistants", "filename": filename, "digest": key(data)}
    result = call(
        c, "files", details, "uploads", live=live, file=(filename, data, "text/plain")
    )
    assert result["filename"] == filename and result["bytes"] == len(data)
    return result["id"]


def search(c, store, q, live, mode):
    body = {"query": q, "max_num_results": 12, "rewrite_query": mode == "rewrite"}
    if mode == "semantic":
        body["ranking_options"] = {
            "hybrid_search": {"embedding_weight": 1.0, "text_weight": 0.0},
            "score_threshold": 0.0,
        }

    return call(
        c,
        f"vector_stores/{store}/search",
        body,
        "hosted",
        live=live,
    )


def run(live, mode="hosted"):
    with client("openai", live) as c, ThreadPoolExecutor(max_workers=4) as executor:
        if live and (OUT / "cleanup").exists():
            raise RuntimeError("This evaluation has been cleaned up")
        docs = corpus()[0]
        ids = list(executor.map(lambda k: upload(c, k, docs[k].text, live), docs))
        print("trial files", len(ids), flush=True)
        body = {
            "name": "podgen-retrieval-comparison-20261214",
            "file_ids": ids,
            "expires_after": {"anchor": "last_active_at", "days": 1},
            "chunking_strategy": {
                "type": "static",
                "static": {"max_chunk_size_tokens": 224, "chunk_overlap_tokens": 32},
            },
        }
        store = call(c, "vector_stores", body, "stores", live=live)["id"]
        if live and not (OUT / "ready.json").exists():
            for i in range(120):
                r = c.get(f"vector_stores/{store}")
                r.raise_for_status()
                status = r.json()
                if i % 5 == 0:
                    print(status["file_counts"], flush=True)
                if status["file_counts"]["in_progress"] == 0 and status["file_counts"][
                    "total"
                ] == len(ids):
                    (OUT / "index_state.json").write_bytes(encode(status))
                    assert status["file_counts"]["completed"] == len(ids)
                    (OUT / "ready.json").write_bytes(encode(status))
                    break
                time.sleep(3)
            else:
                raise TimeoutError("indexing")
        results = list(
            executor.map(lambda q: search(c, store, q, live, mode), questions)
        )
        return dict(zip(ids, docs, strict=True)), results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--live", action="store_true")
    p.add_argument(
        "--mode", choices=["hosted", "semantic", "rewrite"], default="hosted"
    )
    print(len(run(**vars(p.parse_args()))[1]))
