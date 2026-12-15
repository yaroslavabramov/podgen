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
object store. Migrate the selected database with `alembic upgrade head` from
`backend/`, using `PODGEN_DATABASE_URL` for that installation. Migration 0037 adds
only the web adapter's tables and indexes; it preserves production history.

An existing episode can supply the installation's first production preset:

```sh
uv run --project backend python -m podgen.web_setup_cli \
  --reference-state /absolute/path/reference-state.json \
  --episode-run EPISODE_UUID \
  --out tmp/podgen-web.local.json
uv run --project backend python -m podgen.web_cli \
  --config tmp/podgen-web.local.json --env-file .env
```

Open [Podgen](http://127.0.0.1:8100/). Generation and repair are disabled by default.
Add `--enable-paid-actions` to enable those user actions. Add
`--enable-paid-previews` separately for explicitly confirmed conversation auditions.
Voice samples are provisioned once by the operator; listening is an ordinary audio
read and never starts or charges generation. Prepare the catalog before serving:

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

The serial consumer owns a PostgreSQL session lock. Browser closure does not stop
work. A process crash leaves a running command for the next startup to mark
`interrupted`. Continuing requires an explicit user action; the production journal
remains responsible for recovering paid work and refusing uncertain resubmission.
Queued commands survive restarts. Only one active command may exist per episode.
Pause is a separate control so it can reach an in-flight operation.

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
uv run --project backend ruff check backend/src/podgen/web backend/src/podgen/web_cli.py backend/src/podgen/web_setup_cli.py backend/tests/web
```

The [import test](tests/architecture.test.ts) follows TypeScript imports, re-exports,
type references and literal dynamic imports in the configured source files. A failure
prints the circular path. Computed module names are outside this check.

Integration tests use `PODGEN_TEST_DATABASE_URL`, a separate migrated PostgreSQL
database. They do not use `tmp/`, retained evaluation exports or paid providers.
One test runs the complete native production path with local transport fixtures;
coordinate the heavy test slot before running it.
