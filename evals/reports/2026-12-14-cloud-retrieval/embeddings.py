"""Use provider-specific retrieval input formats. Only --live submits new work."""

import argparse
import base64

import numpy as np

from calls import call, client
from cases import CONTROLS, corpus, questions

SPECS = {
    "voyage": ("voyage", "voyage-4-large", 240),
    "large": ("openai", "text-embedding-3-large", 240),
    "small": ("openai", "text-embedding-3-small", 240),
    "gemini": ("google", "gemini-embedding-2", 100),
}


def fetch(conn, name, texts, kind, live):
    provider, model, _ = SPECS[name]
    endpoint = "embeddings"
    if provider == "google":
        endpoint = f"models/{model}:batchEmbedContents"
        prefix = (
            "task: search result | query: "
            if kind == "query"
            else "title: none | text: "
        )
        body = {
            "requests": [
                {
                    "model": "models/" + model,
                    "content": {"parts": [{"text": prefix + t}]},
                    "outputDimensionality": 1024,
                }
                for t in texts
            ]
        }
    else:
        body = {"model": model, "input": texts, "encoding_format": "base64"}
        if provider == "voyage":
            body.update(input_type=kind, truncation=False)
    data = call(conn, endpoint, body, name, live=live)
    if provider == "google":
        vecs = [row["values"] for row in data["embeddings"]]
    else:
        rows = sorted(data["data"], key=lambda r: r["index"])
        assert [row["index"] for row in rows] == list(range(len(texts)))
        vecs = [
            np.frombuffer(base64.b64decode(row["embedding"]), dtype="<f4")
            for row in rows
        ]
    arr = np.asarray(vecs, dtype="float32")
    assert len(arr) == len(texts) and np.isfinite(arr).all()
    norm = np.linalg.norm(arr, axis=1, keepdims=True)
    assert norm.min() > 0
    return arr / norm


def run(name, live=False, probe=False):
    with client(SPECS[name][0], live) as conn:
        q = fetch(conn, name, questions, "query", live)
        c = fetch(conn, name, list(CONTROLS.values()), "document", live)
        print(name, q.shape, c.shape, flush=True)
        if probe:
            return
        _, _, texts = corpus()
        batch = SPECS[name][2]
        scores = []
        for i in range(0, len(texts), batch):
            vectors = fetch(conn, name, texts[i : i + batch], "document", live)
            scores.append(q @ vectors.T)
            if i % (batch * 10) == 0:
                print(name, i + len(vectors), flush=True)
        return np.concatenate(scores, axis=1), q @ c.T


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name", choices=SPECS)
    p.add_argument("--live", action="store_true")
    p.add_argument("--probe", action="store_true")
    run(**vars(p.parse_args()))
