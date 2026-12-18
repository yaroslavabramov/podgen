# Hosted deployment

The [browser API](hosted-api.md) serves accounts, libraries, commands and private
media. A separate [worker](#worker-lifecycle) claims durable
PostgreSQL jobs. Both use the same version of the production engine. The existing
[local UI](../../frontend/README.md) targets a single operator. Serve a hosted
client separately on the API origin. The [qualification report](../../evals/reports/hosted.md)
describes the tested workload, process limits and recovery drill.

## Prepare a release

Use a clean checkout. From `backend/`, build one image for the target platform.
Record its registry digest, source revision, migration head and approved pack
fingerprint together. Keep secrets, models and data outside the build context.

```sh
revision=$(git rev-parse HEAD)
docker build --build-arg REVISION="$revision" -t "podgen:$revision" .
export PODGEN_IMAGE="podgen:$revision"
export PODGEN_MODEL_DIR=/srv/podgen/models
install -d -m 0750 -o 10001 -g 10001 "$PODGEN_MODEL_DIR"
docker run --rm --read-only --user 10001:10001 --cap-drop ALL \
  --tmpfs /tmp:rw,nosuid,nodev,mode=1777,size=256m \
  --mount "type=bind,src=$PODGEN_MODEL_DIR,dst=/models" \
  "$PODGEN_IMAGE" python -m podgen.retrieval prepare
```

This example uses a dedicated cache on Linux with no UID remapping. Create
the directory as an administrator. For rootless Docker or mapped IDs, grant
the container's effective UID access to that directory. Run the installer
using the worker UID. Downloaded weights can be private to their owner.
Only the installer needs write access and access to the model repository.
The running worker mounts the cache read-only and verifies it at startup.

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
[shared voice samples](#publishing-voice-samples-to-hosted-workspaces).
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

For new episodes the worker needs `EXA_API_KEY` for source collection,
`ANTHROPIC_API_KEY` for writing and `OPENAI_API_KEY` for planning, reviews
and follow-up research on specific passages. Include the configured
`credential_env` values for initial research, synthesis and recognition.
Keep these keys in `providers`. Check the operator's model and voice access
before opening paid work. The worker can detect a missing key locally.
An invalid key or exhausted supplier account can still fail at delivery.

Export approved profiles from the local installation that owns them. This
reads the profiles offline and disables browser fallback in the exported pack.
Review the pack for private data, provider configuration and voice rights.
Require audio verification in every offered profile. The fingerprint printed
by the exporter covers the validated pack, independent of JSON whitespace.

On a database migrated to the running backend, `web_setup_cli --episode-run`
measures the selected assembled or accepted solo recording. Export rechecks
the script and assembly in the source project. The pack carries the synthesis
profile, direction, word count, frame count and sample rate. The script, audio,
script hash and episode references stay in the source project.
Use `--omit-duration-reference` to omit this preset measurement.
[Studio defaults](running-an-episode.md#solo-voice-timing) still apply.

```sh
uv run --locked python -m podgen.platform_setup_cli export \
  --config "$LOCAL_CONFIG" --out "$PODGEN_CONFIG_DIR/presets.json"
```

Register one confidential OpenID Connect client with the exact redirect URI
`https://studio.example.org/api/auth/callback` on your own domain. Pin its
issuer and HTTPS endpoints. Require the authorization code flow, S256 PKCE,
`client_secret_basic` and RS256 ID tokens. The client ID must be the sole
audience and, if supplied, the authorized party (`azp`). Each token needs a
`kid` matching one signing key in the JWKS with a 2048–8192 bit RSA modulus. See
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
jq '{mode,objects}' "$PODGEN_CONFIG_DIR/podgen.json" > "$PODGEN_CONFIG_DIR/worker.json"
```

## Generation limits and upgrades

Only the owner and editors can start provider work. Viewers cannot submit it.
Set `limits` in the API configuration before enabling generation. The API
checks the order before enqueueing it. Workers use the approved amounts stored
with the episode or preview and check the spending switch on delivery.
The exact schema is [GenerationLimits](../../backend/src/podgen/web/limits.py).
Set ceilings for duration, research jobs, writing, synthesis, verification,
previews and repair batches. Dollar limits apply to provider operations.
They are never presented as charges to a user. The operator switch blocks new
paid submissions. Native intents and receipts determine which work may resume.
There is no per-provider request counter.

Before upgrading to 0068, drain workers, back up the database, and remove
`max_dispatches` from the API configuration. Rebuild `worker.json` with just
`mode` and `objects` as shown above. This migration drops the unused
outbox and duplicate dispatch registry. Finish open episodes and repair batches
before the upgrade. Their frozen render configurations cannot resume on this
version. Remove `max_attempts` and `max_requests` from standalone recording
inputs. Recognition retries now take a reason and a total dollar ceiling.
Deploy matching services and reapply `deploy/privileges.sql`.

For the 0058 update stop the API and drain all workers before migrating.
Back up the database and private objects. Replace the old configuration's
`funding` object with its `limits` object, removing `max_commands_per_workspace_day`.
Regenerate worker.json and reapply deploy/privileges.sql. Previously admitted
jobs keep their initiator, grant revision and request identities. A populated
credit history moves to the owner-only `podgen_legacy_billing` schema. Services
have no access to it. A fresh installation has no billing tables. Recovery of
the previous schema requires the backup and its matching application image.
Update hosted clients at the same time. Send commands directly, including
preview confirmation and expected revisions. Membership changes take only
a role and the expected revision.

For 0059, stop admission and drain all consumers. Back up the database.
Apply Alembic migrations with the pinned Procrastinate distribution installed.
The migration installs its schema and transfers queued work with its original
due time. Reapply `deploy/privileges.sql` before restarting workers, then the
API. The API can enqueue through authorized command changes. Only the worker
service has direct access to transport tables. Never run a generic Procrastinate
consumer against this database. Use `podgen.web_worker_cli`. No broker or
separate scheduler service is required. Roll back with the matched backup
and image. Keep future library schema upgrades in Alembic.

For 0066, stop the API and cleanup, drain workers and back up both stores.
A fresh install needs no object credentials for this migration. With existing
journal rows, give the migration process read access to the original objects.
Set `PODGEN_JOURNAL_SOURCE` to their absolute directory or to the JSON value of
the `objects` setting. For S3, supply read credentials to that process.
Allow database and WAL space for the journal. The migration verifies the length
and SHA-256 of every imported body and rolls back on failure. It leaves the
original objects intact. Reapply grants, verify the restore inventory and
retain source versions through the last backup that depends on them.
Only then resume cleanup. Rollback requires the matching backup and image.

For an existing S3 journal, substitute the following command for the migration
command in the startup sequence. The read-only credentials file must be readable
by UID 10001. No object credentials stay mounted after the import.

```sh
podgen_compose run --rm --no-deps \
  -e PODGEN_JOURNAL_SOURCE="$(jq -ce .objects "$PODGEN_CONFIG_DIR/worker.json")" \
  -e AWS_SHARED_CREDENTIALS_FILE=/run/secrets/journal_reader \
  -v "$PODGEN_CONFIG_DIR/api_objects:/run/secrets/journal_reader:ro" migrate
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
2. Enforce the [worker network policy](#worker-network-policy)
   outside the application. Compose separates the two networks. Set the
   actual egress rules on the host or network before enabling generation.
   Restrict API egress to the pinned identity, storage and database services.
   The worker image omits Chromium and the separate OCR environment.
3. Back up the database and object versions. Stop incompatible writers.
   Run migrations once as the owner. Migration 0061
   stops if pre-release writing history is present. Preserve that database
   and its objects offline and use a separate database and bucket. Apply the
   [service grants](../../backend/deploy/privileges.sql) as the schema owner
   after each migration. `PGSERVICE` below names a private libpq service for
   that owner on the same database. The SQL file resets the group grants
   on all tables and sequences in the dedicated public schema.
4. Set `BUNDLE_HASH` to the approved fingerprint and `OPERATOR` to the operator's
   audit identity. The initial database gate is open for compatibility.
   Pause it before any process starts with paid flags. For a restored database,
   follow [restore and rollback](#restore-and-rollback) first.
5. Install the pack before
   switching API versions, then repeat after every old API replica has drained.
   This catches signups during the rollout. Installation is idempotent per
   workspace. New signups provision their workspace in the login transaction.

```sh
set -eu
unset PODGEN_PAID_FLAGS
podgen_compose() { docker compose -f deploy/compose.yaml --profile operations "$@"; }
podgen_admin() { podgen_compose run --rm --no-deps -T operator python -m podgen.platform_setup_cli "$@"; }
podgen_compose config --quiet
podgen_compose run --rm --no-deps migrate
PGSERVICE=podgen_migration psql -X -v ON_ERROR_STOP=1 -f deploy/privileges.sql
REV=$(podgen_admin spending-status | jq -er .revision)
PAUSED=$(podgen_admin pause-spending --expected-revision "$REV" --operator "$OPERATOR" \
  --reason "Verify the installation before opening paid work")
REV=$(printf '%s' "$PAUSED" | jq -er 'select(.enabled == false) | .revision')
podgen_admin spending-status | jq -e --argjson rev "$REV" '.enabled == false and .revision == $rev'
podgen_compose run --rm --no-deps worker python -m podgen.retrieval check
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

### Scheduled storage cleanup

Use a dedicated versioned bucket and the matching primary database. Stop cleanup
during restores, failover and rollback. Migrate through `0060_object_retirement`,
apply privileges and drain every older writer, including offline publishers.
An older writer cannot detect retirement. Confirm that backups do not need
any unregistered keys. Keep multipart expiration separate.

Supply `sweep_objects` as a private AWS credentials file with a default profile,
readable by container UID 10001. Restrict it to the deployment bucket. Grant
`ListBucket`, `ListBucketVersions`, `GetBucketVersioning` and `GetObjectVersion`.
Only the maintenance principal should have `DeleteObjectVersion`. Keep delete
permissions away from the API and worker. The [job](../../backend/deploy/sweep-storage.sh)
runs a one-off operator container. It never receives the provider credentials.

Use the same deployment environment as Compose. Set `PODGEN_RETENTION_DAYS` to
a positive number of whole days exceeding the longest backup recovery, upload
and retry window. Review the dry run and pin the exact bucket name in the
scheduler. Run the second command daily with overlapping runs disabled. Alert
on nonzero exit and persist the JSON counts. Omit `--apply-to` for audits.

```sh
deploy/sweep-storage.sh
deploy/sweep-storage.sh --apply-to "$PODGEN_BUCKET"
```

See [version retirement](#version-retirement) for scope
and crash recovery.

## Pilot and operations

- Before enabling external generation, configure the same generation limits
  on both services. Rebuild the worker configuration after changing limits.
- To stop new spending across processes, get the current revision with
  `podgen_admin spending-status`. Use
  `podgen_admin pause-spending --expected-revision "$REV" --operator "$OPERATOR" --reason "$REASON"`.
  Leave workers running for pending replies and reconcile uncertain outcomes.
  To withdraw an account use
  `podgen_admin suspend "$ACCOUNT" --operator "$OPERATOR" --reason "$REASON"`.
  Reinstatement uses `reinstate` and requires a fresh login.
- For an approved pilot verify that `podgen_admin spending-status` still reports
  `enabled: false`. Set `PODGEN_PAID_FLAGS` to the approved combination of
  `--enable-paid-actions` and `--enable-paid-previews`. Recreate the worker
  first, then the API. Verify the loaded pack and limits before using
  `podgen_admin resume-spending --expected-revision "$REV" --operator "$OPERATOR" --reason "$REASON"`
  with the revision returned by the pause. Limit initial
  enrollment to invited accounts and validate one authorized recording through
  acceptance. Keep issuer quotas and provider spend caps in force.
- Start with one episode and one preview slot. A separate slot handles acceptance
  and research polling. A completed poll returns its original command to the
  production pool, including after a restart. Allow 12 requests and at most four
  simultaneous media responses per API process. Reserve 12 pooled connections
  per default API. A fully enabled default worker has a ceiling of **6**
  PostgreSQL sessions. Procrastinate shares one connection across consumers.
  The application pool allows one short transaction per active slot and two
  more for recovery and health checks. It retains at most two idle sessions.
  Count the control slot once whenever commands are enabled. Each additional
  slot adds one connection. Reserve headroom for migrations, monitoring and
  overlapping replicas.
  The service connections require PostgreSQL startup options. They limit a
  lock wait to two seconds and individual statements to 20 seconds in the API
  and 90 seconds in the worker. Transport statements have a five-second limit.
  Admission and recovery use shorter transaction-local limits.
  Drain workers before upgrading through `0065_document_index` and reapply
  the service grants. The API now requires waveform metadata for the player
  and block hashes for audio ranges. Check any pre-release recordings before upgrading.
  A started
  operation whose delivery lost its worker becomes interrupted. Resume only after inspecting
  the provider receipts and the saved stage.
  Give additional replicas distinct private ports or use service networking.
  Drain by SIGTERM. Avoid killing live submissions. Recover interrupted attempts
  according to [worker lifecycle](#worker-lifecycle).
- Scrape private ports 8101 and 8102 at `/metrics`, with jobs `podgen-api`
  and `podgen-worker`. Use the [alert rules](../../backend/deploy/alerts.yaml)
  and configure an alert receiver. Monitor `/livez` and `/readyz`. Startup
  checks storage. Readiness checks the process and database, so monitor object
  availability separately. Track container memory, CPU throttling and OOMs.
  Worker scratch is a 3 GiB tmpfs charged against the 6 GiB memory limit.
  Load test on the deployment hardware before increasing slots or duration.

## Restore and rollback

Stop the API and workers. Keep the proxy closed. Restore PostgreSQL and the
corresponding object versions in isolation. Follow [retention and restore](#retention-and-restore).
Apply the grants to the restored database. Point the operator and worker
configuration at the isolated stores. Check the connection target independently
and set `RESTORED_DATABASE` to the exact PostgreSQL database name.

Run `podgen_admin spending-status` against that copy and set `REV` to its
current revision. The following command pauses spending, invalidates **all**
browser sessions and unfinished logins and audits both actions in one
transaction. It advances the revision even if spending was already paused.
An old command cannot invalidate subsequent logins. If the connection drops,
check the revision and audit history before issuing a new command.

```sh
podgen_admin isolate-restore --database-name "$RESTORED_DATABASE" \
  --expected-revision "$REV" --operator "$OPERATOR" --reason "$REASON"
podgen_compose run --rm --no-deps worker python -m podgen.platform_setup_cli \
  verify-storage --config /run/secrets/worker.json
```

An error blocks reopening. Reapply all access withdrawals and suspensions
after the backup point. Verify an authorized stream and a denied read, then
compare latest job revisions and supplier receipts against
independent records through the outage. Never resubmit a request whose outcome
is unknown. Restore reads first. Resume compatible workers after reconciliation.

Roll back application code only to a digest proven compatible with the current
schema, grants, preset pack and saved operations. Keep spending paused during
the switch. Do not let an older consumer claim
new commands. If no compatible image exists, keep the service closed and
forward-fix the failing version.

## Worker lifecycle

Run `podgen.web_worker_cli` separately from the HTTP process. Commands and voice
previews can enter the queue while workers are offline. The UI shows the
queued state. A worker with the appropriate capability picks up the job when
it returns. Workers register and send heartbeats through Procrastinate.

Hosted commands rely on Procrastinate mutexes. A provider call releases the
application connection. The poll worker checks the saved research cursor before
the GET and commits the observation against the same revision. Local workers
share an advisory lock session with their nested operations because the CLI
can run separately.

Procrastinate 3.12.0 owns delivery, scheduling, worker heartbeats
and concurrency on the same PostgreSQL database. `web_commands` and
`web_auditions` retain the authorized request, progress and outcome. A
[trigger](../../backend/migrations/versions/0063_delivery_scope.py) binds a new
delivery ID in the transaction that admits or defers work. No request text,
credentials or customer identity travels in task arguments. Cancellation
removes a pending delivery. A stale ID cannot activate a later confirmation.

[Workers](../../backend/src/podgen/web/jobs/delivery.py) consume the oldest
eligible delivery at equal priority. Busy projects can have consecutive turns.
Generation and previews each have a separate mutex per project. Acceptance
and research polling share a mutex per episode, so another episode can be
accepted while generation runs or is paused. Delayed jobs yield until due.
A reserved slot handles acceptance and polling. Generation slots for
episodes and previews are set with `--command-slots` and `--preview-slots`. Each consumer polls once
per second through the stock Psycopg connector. Each handoff waits for
the previous task to release its mutex and the next consumer to poll.

Only a queued operation matching the current delivery can start work.
Procrastinate waits two seconds between admission attempts during a spending
pause. A transient database failure can retry up to three times within the
delivery attempt budget. A permanent SQL error interrupts admission immediately.
`web_commands` and `web_auditions` own the operation status. Progress,
dispatch, production writes and settlement require the row to be `running`
with the same delivery ID. Procrastinate only delivers the job.
Graceful shutdown lets Procrastinate drain the tasks and maintain its heartbeat.

Every 30 seconds a worker uses Procrastinate's API to prune workers silent for
30 seconds and abort their deliveries. An operation still queued gets a new
delivery in the same transaction. A started operation without a live delivery
becomes interrupted, so a worker that lost its heartbeat cannot write after
that point. Restart
requires explicit user action. A preview needs fresh confirmation. Reconcile
uncertain provider submissions before any retry.

A pending research response returns the same command to the queue after a
15-second delay. The next attempt checks the new episode revision, keeps the
admitted payload and reopens the existing research job. No slot waits on the
poll interval. A terminal observation marks the original command ready in the
same transaction. Only a production slot can consume it. Pause atomically cancels queued work or requests a stop at the
next dispatch boundary. A later pause also invalidates a claimed resume that
has yet to enter the production coordinator.

The API checks workspace membership when it accepts work. Changing a member's
role or suspending an account advances the affected membership revisions. In
that transaction PostgreSQL interrupts the previous revision's active commands
and auditions. Procrastinate cancels queued deliveries. A running delivery loses
permission to start the next action or publish a result. A request already sent
can still return a receipt. Session logout alone leaves accepted jobs intact.

## Worker network policy

The topic is text. Research can turn links in reports, citations and follow-up answers into source requests. A writing tool can also request a new URL directly. Treat every URL, DNS answer, redirect and document as untrusted.

The operator export disables browser fallback in the hosted copy of each acquisition profile and computes new profile keys and a new pack fingerprint. Existing local profiles keep their settings. Re-export and review any old pack that enabled the browser or omitted the flag. Such profiles fail hosted pack validation, episode pricing, credit reservation and source loading. The worker also checks the pinned profile alongside model credentials before executing an earlier queued run or resume. Deploy the hosted worker without Chromium or Playwright.

Hosted source requests use HTTP on port 80 or HTTPS on 443. Single-label names, credentials, scoped addresses and nonpublic destinations are rejected. Each native connection resolves the destination, checks all returned addresses and connects directly to a checked IP. Every new native request, redirect and range retry checks the current Procrastinate delivery, episode state and spend grant. A response already in flight may finish. Future requests require a fresh check.

Exa discovery checks each URL and authorizes DNS in groups of up to five distinct hosts. Google citation redirects have their own access check and destination lookup. Replaying a captured Contents response requires no DNS or new POST. Before sending a previously planned but unsent batch, the worker rechecks the destinations. If any are disallowed, it leaves the saved request intact and uses guarded native acquisition for the batch.

**Network isolation is required.** Enforce a default-deny outbound policy for the worker at the network boundary. Allow DNS only through the approved resolver, narrow private routes for the database and object store, and the necessary public web and provider traffic. Block access from source retrieval to internal and administrative services, host and cloud metadata, and private or special-use ranges over both IPv4 and IPv6. Include services with public addresses and routes that translate public destinations into private ones. Verify the effective routes and firewall rules for the deployed network. The application cannot infer these from global IP classification. A transparent egress gateway can enforce this separation. The source client ignores environment proxy settings. See the [OWASP SSRF prevention guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

## Object storage

### Integrity and concurrency

For new S3 objects, `PutObject` sends an explicit SHA256 checksum and `IfNoneMatch='*'`. Large objects use sequential multipart upload with bounded seekable file ranges. Each part has a server-validated SHA256. Completion is conditional and its composite SHA256 must match the locally computed checksum of part digests. The multipart metadata records actual part boundaries; the complete input SHA256 is checked while calculating them. ETags are only opaque part handles.

A preexisting object is checked with `HeadObject(ChecksumMode='ENABLED')`: length, media type and the server's checksum must match the incoming staged content. A known checksum mismatch is an error, never a reason to overwrite. Multipart checksums are compared using the stored part boundaries. Historical objects without usable server SHA256 require one bounded streaming GET; user metadata or an ETag alone cannot establish integrity. This fallback never uploads a replacement.

Two concurrent writers may both transfer bytes, particularly multipart parts, but conditional completion permits only one finalized object/version. The losing upload is aborted and the winner is verified. A 409 without an available winner is an explicit failure; a later operation retries the same content key. Lost responses and failed DB publication likewise reuse that key instead of creating a new random object. Filesystem publication uses an atomic hard link, checks stored bytes in bounded chunks, and fsyncs the parent chain including the store root.


### Failure boundaries

A successful object write followed by failed or denied database publication can leave **one unregistered content-addressed object**. A retry verifies and reuses it. It is deliberately not deleted on failure: another publisher may already reference the same object. Rolling deployment alongside an old random-key writer can also leave that one unused deterministic object when the legacy writer wins the DB constraint. The maintenance job can retire an abandoned deterministic version after the recovery window.

Owned multipart uploads are aborted on ordinary errors, including losing a conditional race. Process death, a lost create-upload response, or a failed abort can leave incomplete parts. Deployments need an S3 `AbortIncompleteMultipartUpload` lifecycle rule. A process killed during local staging can leave `.upload-*` files; cleanup of abandoned staging and unregistered objects still requires reconciliation with a safety window. The existing platform lifecycle contract remains in effect.

The S3-compatible endpoint must support conditional PUT/complete, SHA256 part/object receipts and checksum-enabled HEAD. New writes fail closed if it omits required integrity receipts; there is no silent weakening for an incompatible endpoint. The tested SDK floor is boto3/botocore 1.43.124. HEAD requires permissions sufficient to distinguish a missing key and retrieve stored checksums (including applicable KMS permissions).


### Version retirement

The [scheduled sweep](#scheduled-storage-cleanup) scans
current keys one S3 page at a time. It checks old content-addressed keys against
the `blobs` catalog in batches. Private journal bytes live in PostgreSQL
from migration 0066 onward. Unknown projects, legacy paths,
multiple versions, delete markers and missing or inconsistent upload metadata
are outside its scope. It never downloads the body.

For each candidate the operator takes the same project write lock as the
publishers, rereads the catalog under READ COMMITTED and records the exact
version in `retired_object_versions`. Only after commit does it request deletion
of that version. A publisher that registered first keeps its object. A publisher
that verified the retired version before losing the lock rolls back its whole
registration. Concurrent repeatable-read writers
retry SQL on serialization failure. A retry of the sweep can finish a failed or
uncertain delete. Reuploading the same bytes creates an independent version.
Keep retirement records with the project, including through restore. The table
grows by one row per retired version.

### Retention and restore

- **Worker scratch.** Give each worker private temporary space. A job keeps
  at most 128 anonymous Unicode projections and 256 MiB in total. One larger
  document can occupy the cache alone, up to four times its original byte
  length. Job exit, cancellation and handoff to a later poll close the files.
  Size the volume for all concurrent jobs, their largest individual documents,
  upload staging and codec scratch. A standalone text reader owns its projection
  until that reader is released.
- **Failed writes.** Set the incomplete multipart expiry later than the longest
  allowed active upload. After a crash, clean named staging files only after
  the owning process has stopped. Quarantine unregistered keys for longer than
  the upload and retry window. Use version retirement for eligible S3 objects. For manual cleanup,
  exclude active writers and reconcile historical keys and retained backups.
  Avoid a bucket-wide expiry rule on completed objects.
- **Shared and archived data.** Keep published objects and their versions while
  any live, archived or recoverable record refers to them. Archiving an episode
  changes its visibility in the library. Shared samples retain their native
  receipts after a catalog revocation.
- **Backups.** Protect database backups and object versions together. Record the
  database restore point and corresponding bucket versions. Retain those versions
  through the last backup that needs them. Set the retention period and deletion
  process for the deployment before accepting customer data.
- **Restore.** Keep dispatch and public access closed. Restore PostgreSQL and
  object versions to the same point, then apply later suspensions and catalog
  revocations and invalidate old sessions. Verify stored lengths
  and SHA256 against the restored bindings. Exercise a range, a waveform and a
  denied read under separate principals. Reconcile later receipts, outstanding
  holds and uncertain paid calls before enabling workers.

## Publishing voice samples to hosted workspaces

Use a separate local-mode operator configuration. It must point to the hosted
PostgreSQL database and [private S3 bucket](#object-storage).
Its project must have no workspace and the configured actor must have the
`operator` role. Select compatible synthesis profiles and languages in its
presets. Use a dedicated, trusted database login with the `podgen_catalog`
group from the [service grants](../../backend/deploy/privileges.sql).
The group can append native audio receipts. It has no authority over customer
sessions or job state. Grant the publisher temporary access to
the shared bucket and required speech credentials separately from either
runtime process. The hosted API
lists built-in Gemini voices and approved catalog entries without a provider key.

Run the following commands from the backend environment. The first discovers
voices and releases an already prepared catalog. A zero spending cap stops the
batch if new reservations are required. Only set a positive cap with an approved
budget. Omitting `--publish-catalog` prepares private project samples as before.

```sh
python -m podgen.web_voice_samples_cli --config operator.json --publish-catalog --max-cost-usd 0
python -m podgen.web_voice_samples_cli --config operator.json --revoke SAMPLE_KEY
```

The publication command prints each approved voice ID and its sample key. The
second command permanently withdraws one key. It requires PostgreSQL alone.
Rerunning publication skips withdrawn keys before budgeting. Once a complete
batch succeeds, the catalog links each approved native listening copy without
copying audio to tenant projects. Existing and new workspaces use these links
immediately. Every playback request rechecks the caller, the publisher's role,
the exact recording binding and catalog revocations. Personal previews and unreleased
operator samples remain private.
