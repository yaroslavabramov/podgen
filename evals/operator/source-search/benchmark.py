"""Run pinned retrieval questions locally, with real models and a disposable test database."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from podgen.persistence.database import Database, query
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository
from podgen.retrieval.config import PROFILE, streaming_profile
from podgen.retrieval.hybrid import HybridSearch
from podgen.retrieval.streaming import StreamingSearch
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.source_search_index import PostgresSearchIndex
from podgen.runtime.evaluation.streaming_search_index import StreamingSearchIndex
from podgen.writing.source_tools.contracts import Search
from podgen.writing.source_tools.corpus import PAGE_CHARS, Source

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def documents(case, retained):
    docs = {}
    for key, spec in case["sources"].items():
        digest = spec["sha256"]
        path = ROOT / spec["path"] if "path" in spec else retained / f"{digest}.txt"
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Changed source {path}")
        docs[key] = Source(spec["title"], data.decode("utf-8"), digest)
    return docs


def normalize(text):
    return " ".join(text.casefold().split())


def measure(engine, check, question):
    target = check["source"]
    text = engine.documents[target].text
    markers = [normalize(m) for m in check["markers"]]

    def found(value):
        normalized = normalize(value)
        return any(marker in normalized for marker in markers)

    if not found(text):
        raise ValueError(f"Missing reference passage in {target}")
    args = Search(query=question, within=check.get("within"), offset=0)
    hits = engine.search(args)["hits"]
    ranked = engine.diagnostics(args)["ranked"]

    def first(rows, extract):
        for rank, row in enumerate(rows, 1):
            if row["source_id"] == target and found(extract(row)):
                return rank
        return None

    def window(row):
        return text[row["start"] : row["end"]]

    def opened(row):
        start = row["read_start"]
        return text[start : start + PAGE_CHARS]

    rank = first(ranked, window)
    match = ranked[rank - 1] if rank else {}
    return dict(
        question=question,
        source=target,
        within=args.within,
        returned=len(hits),
        ranked_window=rank,
        branch_ranks=match.get("branch_ranks"),
        fusion_rank=match.get("fusion_rank"),
        first_page_window=first(hits, window),
        preview=first(hits, lambda row: row["preview"]),
        opened=first(hits, opened),
        locations=[(hit["source_id"], hit["start"], hit["end"], hit["read_start"]) for hit in hits],
    )


def evaluate(journal, case, docs, version):
    ref = journal.record(dict(contract="search-evaluation/1", sources=case["sources"]))
    if version == "v1":
        index = PostgresSearchIndex(journal, ref, PROFILE)
        engine = HybridSearch(docs, {}, PROFILE, index=index)
    else:
        profile = streaming_profile()
        index = StreamingSearchIndex(journal, ref, profile, run_id=uuid4())
        engine = StreamingSearch(docs, {}, profile, index=index)
    return [measure(engine, check, question) for check in case["checks"] for question in check["queries"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retained", type=Path, help="Run the extended set from SHA-256 named text files")
    parser.add_argument("--version", choices=("v1", "current"), default="current")
    args = parser.parse_args()
    suite = "retained" if args.retained else "november"
    cases = json.loads((HERE / f"{suite}.json").read_text())
    db = Database(os.environ["PODGEN_TEST_DATABASE_URL"])
    project, actor = uuid4(), uuid4()
    folder = ROOT / "tmp" / "source-search" / str(project)
    folder.mkdir(parents=True)
    print(folder, flush=True)
    try:
        repo = Repository(db, FileObjectStore(folder / "objects"), actor, purpose="evaluation")
        with db.transaction() as tx:
            query(tx, "INSERT INTO projects(project_id,namespace_kind) VALUES(:p,'tenant')", p=project)
            query(tx, "INSERT INTO project_members VALUES(:p,:a,'owner')", p=project, a=actor)
        journal = EvaluationJournal(repo, project)
        results = {}
        for case in cases:
            docs = documents(case, args.retained)
            rows = evaluate(journal, case, docs, args.version)
            results[case["case"]] = rows
            counts = {
                key: sum(row[key] is not None for row in rows)
                for key in ("preview", "first_page_window", "opened")
            }
            print(case["case"], len(rows), counts, flush=True)
        summary = dict(version=args.version, suite=suite, results=results)
        (folder / "results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
