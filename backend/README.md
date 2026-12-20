# Podgen backend

The backend runs the podcast workflow and records the material, model calls and audio behind each episode. PostgreSQL stores identities, revisions, permissions and execution state. Original documents, exported scripts and media live in object storage. The episode CLI coordinates research, source acquisition, planning, writing, two independent readings, revision and audio assembly.

## Local setup

From the repository root, install Python 3.12 or newer and the locked dependencies with uv. The examples below use the development PostgreSQL and MinIO services bundled in [compose.yaml](compose.yaml).

```sh
uv sync --directory backend --locked --all-extras
uv run --directory backend python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
docker compose -p podgen-dev -f backend/compose.yaml up -d --build
export PODGEN_DATABASE_URL='postgresql+psycopg://podgen:podgen-test-only-password@127.0.0.1:55440/podgen_wp01'
uv run --directory backend alembic upgrade head
```

The tiktoken command downloads the vocabulary once for local input estimates. Run it under the worker account before going offline. The container image already includes the vocabulary.

Wait for PostgreSQL to become healthy before applying migrations. The Compose stack uses PostgreSQL 17 with pgvector and binds both services to loopback. Use a dedicated database for tests. Local source retrieval also needs the pinned encoder and reranker. Install those separately with `uv run --directory backend python -m podgen.retrieval prepare`. Audio decoding and assembly require FFmpeg. See [running an episode](../docs/operations/running-an-episode.md) for additional prerequisites.

## Try the storage contracts

A synthetic GPS walkthrough exercises canonical artifacts and their relationships. It uses the local database and filesystem object store and makes no model calls:

```sh
export PODGEN_DEMO_DIR="$(pwd)/tmp/storage-demo"
mkdir -p "$PODGEN_DEMO_DIR"
uv run --directory backend python -m tests.demo \
  --out "$PODGEN_DEMO_DIR/storage-demo.json" --objects "$PODGEN_DEMO_DIR/storage-objects"
```

## Development checks

The contract tests and TypeScript vectors run without a provider account. The TypeScript check requires a Node release that supports `--experimental-strip-types` (Node 22.6 or later).

```sh
uv run --directory backend pytest -q tests/test_canonical.py
node --experimental-strip-types contracts/check-golden.ts
```

For the integration suite, set `PODGEN_TEST_DATABASE_URL` to a migrated test database and `PODGEN_TEST_S3_ENDPOINT` to the local MinIO endpoint. Migration tests require permission to create and remove isolated test databases. Missing integration services produce explicit skips. Run a single heavy suite at a time.

```sh
export PODGEN_TEST_DATABASE_URL="$PODGEN_DATABASE_URL"
export PODGEN_TEST_S3_ENDPOINT='http://127.0.0.1:59091'
export PODGEN_TEST_MIGRATIONS=1
uv run --directory backend pytest -q
uv run --directory backend ruff check src tests migrations ocr/tests
```

The [OCR worker](ocr/pyproject.toml) runs in its own Python environment. Run its compatibility tests with `uv run --project backend/ocr --python 3.13 pytest backend/ocr/tests`.

## Interfaces

| Task | Entry point |
| --- | --- |
| Use the local web interface | [Web setup and operation](../frontend/README.md) |
| Integrate a hosted client and generate its schema | [Hosted browser API](../docs/operations/hosted-api.md) |
| Run the API, worker and operator tools | [Deployment](../docs/operations/deployment.md) |
| Inspect the initial research brief | [Research prompts](src/podgen/research/prompts/) and [episode version selection](src/podgen/episodes/production/dossier.py) |
| Inspect recording, writing and review instructions | [Writing prompts](src/podgen/writing/prompts/README.md) |
| Prepare or run one episode from a topic | [Running an episode](../docs/operations/running-an-episode.md) |
| Preview a role request or run an isolated writing cycle | [Writing evaluation](WRITING-EVALUATION.md) |
| Validate an interchange package and regenerate schemas | [Canonical contracts](../contracts/README.md) |
| Inspect editorial wire contracts and revision addressing | [Writing schemas](schemas/README.md) |

Design decisions are recorded in [docs/decisions](../docs/decisions/README.md).
