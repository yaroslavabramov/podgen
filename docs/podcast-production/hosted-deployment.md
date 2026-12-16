# Hosted deployment

The [browser API](hosted-api.md) serves accounts, libraries, commands and private
media. A separate [worker](web-interface.md#worker-lifecycle) claims durable
PostgreSQL jobs. Both use the same version of the production engine. The existing
[local UI](../../frontend/README.md) targets a single operator. Serve a hosted
client separately on the API origin.

## Prepare a release

Use a clean checkout. From `backend/`, build one image for the target platform.
Record its registry digest, source revision, migration head and approved pack
fingerprint together. Keep secrets, models and data outside the build context.

```sh
revision=$(git rev-parse HEAD)
docker build --build-arg REVISION="$revision" -t "podgen:$revision" .
export PODGEN_MODEL_DIR=/srv/podgen/models
export PODGEN_SEARCH_CACHE="$PODGEN_MODEL_DIR"
uv run --locked python -m podgen.retrieval prepare
uv run --locked python -m podgen.retrieval check
```

For [Compose](../../backend/deploy/compose.yaml), set `PODGEN_IMAGE` to the
immutable image reference, `PODGEN_CONFIG_DIR` to the private directory below
and `PODGEN_TRUSTED_PROXY` to the exact proxy peer IPs or CIDRs seen by
Uvicorn. Start with `PODGEN_PAID_FLAGS` unset. Use a dedicated PostgreSQL
database with pgvector, direct connections or session pooling, and a private
versioned S3 bucket. Protect database connections with verified TLS. Assign a
dedicated migration owner and separate API, worker and operator logins. Grant
each login only its corresponding group role. Reserve schema creation for migration.
Create these unprivileged groups once, before applying the grants.

```sql
CREATE ROLE podgen_api NOLOGIN;
CREATE ROLE podgen_worker NOLOGIN;
CREATE ROLE podgen_operator NOLOGIN;
CREATE ROLE podgen_catalog NOLOGIN;
```

Leave `podgen_catalog` without a login unless preparing
[shared voice samples](show-casting.md#publishing-samples-to-hosted-workspaces).
Use a separate trusted publisher for that offline job.

The API and worker are trusted backend services. Database roles divide their
duties. Workspace access is enforced on each application operation. Never
issue a database login to a browser account. The internal project actor owns
archived work. The initiating membership and its revision authorize a job.

## Private files

Use a secret manager or protected files readable by container UID 10001.
Compose bind-mounts file secrets. Check permissions inside each container.
A plain secret file contains only the value, without a variable assignment.

| File | Contents and access |
| --- | --- |
| `migration_db`, `operator_db`, `api_db`, `worker_db` | Separate `postgresql+psycopg://…` URLs. Each service receives only its own. |
| `api_objects`, `worker_objects` | Separate AWS shared credentials files with a `[default]` profile. Permit signed HeadBucket, HEAD and GET. Workers also need conditional writes and multipart upload and abort. Keep published data private and disallow runtime deletion. |
| `oidc` | Confidential client secret, API only. |
| `providers` | Worker-only dotenv with the keys required by the approved profiles. Leave empty for a deployment with no paid calls. |
| `presets.json` | Reviewed profile pack for the API and provisioning command. |
| `podgen.json`, `worker.json` | Browser and worker configuration respectively. |

Export approved profiles from the local installation that owns them. This
reads the profiles offline and disables browser fallback in the exported pack.
Review the pack for private data, provider configuration and voice rights.
Use `--omit-duration-reference` to exclude the reference when necessary.
Require audio verification in every offered profile. The fingerprint printed
by the exporter covers the validated pack, independent of JSON whitespace.

```sh
uv run --locked python -m podgen.platform_setup_cli export \
  --config "$LOCAL_CONFIG" --out "$PODGEN_CONFIG_DIR/presets.json"
```

Register one confidential OpenID Connect client with the exact redirect URI
`https://studio.example.org/api/auth/callback` on your own domain. Pin its
issuer and HTTPS endpoints. Require the authorization code flow, S256 PKCE,
`client_secret_basic` and RS256 ID tokens. See
[ID token validation](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation)
and [OAuth security guidance](https://www.rfc-editor.org/rfc/rfc9700.html).
Use one origin without a trailing slash. Replace the example values and the
fingerprint in `podgen.json` before startup.

```json
{
  "mode": "hosted",
  "objects": {"bucket": "podgen-private-example", "region": "eu-west-1"},
  "provider": {
    "public_origin": "https://studio.example.org",
    "issuer": "https://login.example.org",
    "authorization_endpoint": "https://login.example.org/authorize",
    "token_endpoint": "https://login.example.org/token",
    "jwks_uri": "https://login.example.org/keys",
    "client_id": "podgen"
  },
  "presets_file": "presets.json",
  "bundle_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "registration": "closed",
  "approved_subjects": []
}
```

Set an optional HTTPS `objects.endpoint_url` for compatible storage. For an
invited pilot add the issuer's exact subject IDs to `approved_subjects`.
Registration controls creation of new accounts. Suspend an existing account
to withdraw access. Keep provider endpoints and identity settings off workers.

```sh
umask 077
jq '{mode,objects,funding}' "$PODGEN_CONFIG_DIR/podgen.json" > "$PODGEN_CONFIG_DIR/worker.json"
```

## Start with spending disabled

1. Configure the TLS proxy before accepting a login. Serve the client at
   `/`, proxy `/api/` and `/openapi.json` to loopback port 8100. Preserve
   the public Host and Origin, replace forwarded headers with the real
   client IP and HTTPS scheme, and block direct access. Keep cookies,
   callback query strings, request bodies and response data out of logs.
   Disable shared caching and buffering of private streams. Apply fleet-wide
   rate limits, header and body limits, slow-client deadlines and TLS policy
   at the edge. The application also checks session, origin and CSRF.
2. Enforce the [worker network policy](source-acquisition-runtime.md#hosted-worker-network-policy)
   outside the application. Compose separates the two networks. Set the
   actual egress rules on the host or network before enabling generation.
   Restrict API egress to the pinned identity, storage and database services.
   The worker image omits Chromium and the separate OCR environment.
3. Back up the database and object versions. Stop incompatible writers.
   Run migrations once as the owner. Apply the
   [service grants](../../backend/deploy/privileges.sql) as the schema owner
   after each migration. `PGSERVICE` below names a private libpq service for
   that owner on the same database. The SQL file resets the group grants
   on all tables and sequences in the dedicated public schema.
4. Set `BUNDLE_HASH` to the approved fingerprint. Install the pack before
   switching API versions, then repeat after every old API replica has drained.
   This catches signups during the rollout. Installation is idempotent per
   workspace. New signups provision their workspace in the login transaction.

```sh
podgen_compose() { docker compose -f deploy/compose.yaml --profile operations "$@"; }
podgen_admin() { podgen_compose run --rm --no-deps operator python -m podgen.platform_setup_cli "$@"; }
podgen_compose config --quiet
podgen_compose run --rm --no-deps migrate
PGSERVICE=podgen_migration psql -X -v ON_ERROR_STOP=1 -f deploy/privileges.sql
podgen_admin install --pack /run/secrets/presets.json --bundle-hash "$BUNDLE_HASH"
podgen_compose up -d --wait worker api
podgen_admin install --pack /run/secrets/presets.json --bundle-hash "$BUNDLE_HASH"
podgen_admin spending-status
```

Check both private `/readyz` endpoints and the public schema. Exercise login,
session refresh, a show edit, a stale revision, cross-workspace denial, logout
and range playback on a retained test recording. A successful callback redirects
to the client at `/`. A closed registration or suspended account can reject it.
The browser session lasts 12 hours. Login attempts expire after 10 minutes.
Periodically run `podgen_admin purge-expired` until the reported count is zero.
It deletes at most 1,000 expired records from each table per invocation.

## Pilot and operations

- Apply an explicit [funding policy](workspace-funding.md) to both configurations.
  Rebuild the worker projection. Give the pilot workspace credits through
  `podgen_compose run --rm --no-deps operator python -m podgen.treasury_cli` with
  the documented adjustment arguments. Default credit is zero. No commercial
  tariff, checkout, automatic recharge or payment webhook ships with this setup.
- To stop new spending across processes, get the current revision with
  `podgen_admin spending-status`. Use
  `podgen_admin pause-spending --expected-revision "$REV" --operator "$OPERATOR" --reason "$REASON"`.
  Leave workers running for pending replies and reconcile uncertain outcomes.
  To withdraw an account use
  `podgen_admin suspend "$ACCOUNT" --operator "$OPERATOR" --reason "$REASON"`.
  Reinstatement uses `reinstate` and requires a fresh login.
- For an approved pilot set `PODGEN_PAID_FLAGS` to the approved combination of
  `--enable-paid-actions` and `--enable-paid-previews`. Recreate the worker
  first, then the API. Verify the loaded pack and limits before using
  `resume-spending` with the latest revision, operator and reason. Limit initial
  enrollment to invited accounts and validate one authorized purchase through
  settlement. Keep issuer quotas and provider spend caps in force.
- Start with one episode and one preview slot, 12 requests and at most four
  simultaneous media responses per API process. Reserve 14 pooled connections
  per default API and 12 per fully enabled worker plus a dedicated listener
  per worker. Allow headroom for migrations, monitoring and overlapping replicas.
  Give additional replicas distinct private ports or use service networking.
  Drain by SIGTERM. Avoid killing live submissions. Recover expired attempts
  according to [worker lifecycle](web-interface.md#worker-lifecycle).
- Scrape private ports 8101 and 8102 at `/metrics`, with jobs `podgen-api`
  and `podgen-worker`. Use the [alert rules](../../backend/deploy/alerts.yaml)
  and configure an alert receiver. Monitor `/livez` and `/readyz`. Startup
  checks storage. Readiness checks the process and database, so monitor object
  availability separately. Track container memory, CPU throttling and OOMs.
  Worker scratch is a 3 GiB tmpfs charged against the 6 GiB memory limit.
  Load test on the deployment hardware before increasing slots or duration.

## Restore and rollback

Keep the proxy closed and stop workers. Restore PostgreSQL and the corresponding
object versions in isolation. Follow [retention and restore](blob-publication.md#retention-and-restore).
Pause spending, invalidate sessions and pending login attempts, and reapply
all later access withdrawals before admitting any traffic. For a quiescent
restore, point the configuration at the restored stores and verify every
published and private execution object.

```sh
podgen_compose run --rm --no-deps worker python -m podgen.platform_setup_cli \
  verify-storage --config /run/secrets/worker.json
```

An error blocks reopening. Verify an authorized stream and a denied read, then
compare balances, holds, latest job revisions and supplier receipts against
independent records through the outage. Never resubmit a request whose outcome
is unknown. Restore reads first. Resume compatible workers after reconciliation.

Roll back application code only to a digest proven compatible with the current
schema, grants, preset pack and saved operations. Keep spending paused during
the switch. Do not downgrade a populated ledger or let an older consumer claim
new commands. If no compatible image exists, keep the service closed and
forward-fix the failing version.
