# Podgen interface

React + TypeScript + TanStack Query. The visual reference is `design/ui-mockup/`.
The application uses the existing production coordinator through `podgen.web`.
There is no demo database, fake playback, simulated progress or browser-owned
production state. See [architecture and availability](../docs/podcast-production/web-interface.md).

## Run locally

From the repository root:

```sh
uv sync --locked --project backend
npm ci --prefix frontend
npm run --prefix frontend build
```

The backend needs an existing authorized project, PostgreSQL and its filesystem
object store. Stop existing consumers and let their in-flight calls finish. Migrate the selected
database with `alembic upgrade head` from `backend/`, using
`PODGEN_DATABASE_URL` for that installation. Migration 0050 marks any
remaining pre-lease claims as interrupted.

An existing episode can supply the installation's first production preset:

```sh
uv run --project backend python -m podgen.web_setup_cli \
  --reference-state /absolute/path/reference-state.json \
  --episode-run EPISODE_UUID \
  --out tmp/podgen-web.local.json
uv run --project backend python -m podgen.web_cli \
  --config tmp/podgen-web.local.json --env-file .env
```

Open [Podgen](http://127.0.0.1:8100/). The API serves the library independently.
Start the worker in another terminal for episode commands, including acceptance.

```sh
uv run --project backend python -m podgen.web_worker_cli \
  --config tmp/podgen-web.local.json --env-file .env
```

Generation and repair are off by default. To allow them, add `--enable-paid-actions`
to **both** commands. For explicitly confirmed conversation auditions, add
`--enable-paid-previews` on both sides. The API and worker must share the same
configuration, PostgreSQL database and object store. Put provider credentials in
the worker environment. Enabling a paid worker allows it to pick up previously
approved queued work immediately.

Voice samples are provisioned once by the operator. Playback never starts or
charges generation. The following catalog preparation can incur provider costs.

```sh
uv run --project backend python -m podgen.web_voice_samples_cli \
  --config tmp/podgen-web.local.json --env-file .env --max-cost-usd 8
```

The editor selects language and one or two hosts separately. To enable English
alongside existing Russian Gemini presets, add `"show_languages": ["ru", "en"]`
to the installation JSON before provisioning samples. Existing preset identities
remain unchanged. The English catalog offers 30 multilingual studio voices with
English recordings; Russian recordings remain separate.

The batch skips published samples and spaces new work to respect provider limits.
Missing samples have unavailable playback, with no paid fallback in the interface. Starting the server never
starts an unsubmitted episode. Accepted package downloads and listening need no
provider calls. Preparation validates saved model profiles but does not generate.

The installation JSON contains the database location and exact private production
presets; keep it outside version control. The setup command creates it with mode
0600 and refuses to overwrite an existing file. Additional presets may be placed
in its `presets` array, each with a unique `id`, a display `name`, and a complete
validated `ProductionConfig` in `configuration`. A changed preset fingerprint
requires updating a show's settings before preparing a new episode.

For development, run the API above and `npm run --prefix frontend dev` in another
terminal. Vite proxies `/api` to port 8100. Production serves the built assets and
API from the same origin. Hash routes preserve direct links without a rewrite.

## Boundaries

This is a local operator application, bound to 127.0.0.1. It is not an internet
account/login service. Never put it behind an external proxy without implementing
user authentication and a deployment authorization boundary.

The worker uses a dedicated PostgreSQL session for notifications and readiness.
Use direct connections or session pooling. One project can run one episode
command and one preview concurrently, across all processes. The worker defaults
to one slot per enabled lane. Use `--command-slots` and `--preview-slots` to
assign up to three active slots per process, or zero to disable a lane.

Closing a tab leaves admitted jobs in the database. When research is still
running at the provider, the worker releases its slot and checks the same remote
job again after 15 seconds. Pause cancels queued or waiting work and stops
in-flight work at the next safe boundary. SIGINT and SIGTERM drain active jobs.
After a crash, a surviving or restarted worker marks only expired claims
`interrupted`. A live worker renews its two-minute lease every 40 seconds.
Continue interrupted work explicitly. The native journals preserve receipts
and block unsafe resubmission. See the [queue contract](../docs/podcast-production/web-interface.md#worker-lifecycle).

Show edits use compare-and-swap revisions. Episode inputs and downloaded media are
bound to exact versions. The server checks access at each request. Audio supports
HTTP byte ranges without materializing the entire master in Python memory.
The local object store's immutable publication contract establishes content
identity; range playback checks the descriptor and stored length, not a fresh
whole-file hash on every seek.

## Checks

```sh
npm run --prefix frontend test
npm run --prefix frontend build
uv run --project backend pytest -q backend/tests/web
uv run --project backend ruff check backend/src/podgen/web backend/src/podgen/web_cli.py backend/src/podgen/web_worker_cli.py backend/src/podgen/web_setup_cli.py backend/tests/web
```

The [import test](tests/architecture.test.ts) follows TypeScript imports, re-exports,
type references and literal dynamic imports in the configured source files. A failure
prints the circular path. Computed module names are outside this check.

Integration tests use `PODGEN_TEST_DATABASE_URL`, a separate migrated PostgreSQL
database. They do not use `tmp/`, retained evaluation exports or paid providers.
One test runs the complete native production path with local transport fixtures;
coordinate the heavy test slot before running it.
