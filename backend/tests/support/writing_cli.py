"""Shared writing cli test inputs and helpers."""

import os
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "PODGEN_TEST_EDITORIAL_ROOT",
        Path(__file__).resolve().parents[3] / "evals/cases/development/wp02-batch-01",
    )
)
