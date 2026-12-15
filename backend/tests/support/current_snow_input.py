"""Shared current snow input test inputs and helpers."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


CORPUS = ROOT / "evals/cases/development/wp02-batch-01"


def source_file(document):
    base = ROOT / "evals" if document["source_path"].startswith("editorial-inputs/") else CORPUS
    return base / document["source_path"]
