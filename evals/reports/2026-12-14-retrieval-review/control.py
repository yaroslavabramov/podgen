"""Contrast the original out-of-corpus question with two short, relevant summaries.

These English controls were written for this check. Neither is an indexed source.
"""

import os
from unittest.mock import patch

from inference import DATA, TMP, Models, load, sources

CONTROLS = {
    # https://pubmed.ncbi.nlm.nih.gov/25376995/
    "Australia": "The second Australian Study of Health and Relationships used telephone interviews with a representative sample of 9,963 men and 10,131 women across Australia. Compared with the earlier survey, more respondents reported having tried oral sex at least once. About a quarter of the most recent heterosexual encounters included oral sex.",
    # https://pubmed.ncbi.nlm.nih.gov/36151751/
    "US": "Researchers asked 1,300 women and 1,225 men about their most recent sexual encounter. This US survey recruited a nationally representative sample of adults. The researchers looked at pleasure, orgasm and how long the encounter lasted. Oral sex was common, as were kissing, cuddling and vaginal intercourse.",
}


def run():
    docs = sources()
    base = TMP / "2026-12-14-ranking-diagnosis"
    ordered = load(base / "0-ordered.json")
    batch = [docs[h["id"]].text[h["start"] : h["end"]] for h in ordered[232:240]]
    with patch.object(os, "cpu_count", return_value=2):
        m = Models()
    for i in range(3):
        variants = load(DATA / f"n{i}.json")
        ranks = variants["branches"]["dense"]
        q = variants["q"]
        print(q, [(k, a) for k, a, *_ in ranks[:6]])
        qv = m.query(q).astype("float64")
        print(
            "joint batch", m.rerank(q, [*batch[:5], *CONTROLS.values(), batch[6]])[5:]
        )
        ocr = m.rerank(q, batch)[6]
        for label, passage in CONTROLS.items():
            vector = m.embed([passage])[0].astype("float64")
            cosine = (qv @ vector) / ((vector @ vector) * (qv @ qv)) ** 0.5
            ahead = sum(score > cosine for *_, score in ranks)
            sample = batch.copy()
            sample[6] = passage
            score = m.rerank(q, sample)[6]
            print(
                label,
                "dense comparison",
                ahead + 1 if ahead < 96 else ">96",
                "score",
                score,
                "OCR",
                ocr,
            )


if __name__ == "__main__":
    run()
