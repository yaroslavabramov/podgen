"""Delete only the disposable store and exact file IDs returned for this evaluation."""

import gzip
import json
from concurrent.futures import ThreadPoolExecutor

from calls import OUT, client, encode, load


def remove(c, kind, obj):
    uid = obj["id"]
    assert "/" not in uid
    if kind == "files":
        assert obj["filename"].startswith("podgen-bench-1214-S")
        assert uid.startswith("file-")
    else:
        assert obj["name"] == "podgen-retrieval-comparison-20261214"
        assert uid.startswith("vs_")
    receipt = OUT / "cleanup" / uid
    if receipt.exists():
        assert load(receipt)["deleted"]
        return
    result = c.delete(kind + "/" + uid)
    result.raise_for_status()
    detail = result.json()
    assert detail["id"] == uid and detail["deleted"]
    receipt.write_bytes(encode(detail))


def created(kind):
    return [
        json.loads(gzip.decompress(p.read_bytes()))
        for p in (OUT / kind).glob("*/response.gz")
    ]


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["--delete-trial"]:
        raise SystemExit(
            "Use --delete-trial to delete this run's temporary store and uploads"
        )
    (OUT / "cleanup").mkdir(exist_ok=True)
    with client("openai", True) as c, ThreadPoolExecutor(4) as pool:
        for store in created("stores"):
            remove(c, "vector_stores", store)
        list(pool.map(lambda f: remove(c, "files", f), created("uploads")))
    print(len(list((OUT / "cleanup").iterdir())), "deletions confirmed")
