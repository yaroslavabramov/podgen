# Hosted browser API

Use the hosted OpenAPI 3.1 document to generate client types. The API serves it at
`GET /openapi.json`. To export the same routes without a database, credentials,
object storage or a running server, run this from [backend](../../backend/).

```sh
uv run --frozen python -m podgen.web_cli --hosted-openapi > /tmp/podgen-openapi.json
```

For TypeScript, the following command keeps optional request fields such as
`retry_recognition` optional even when the server supplies a default.

```sh
npx --yes openapi-typescript@7.10.1 /tmp/podgen-openapi.json --default-non-nullable false -o /tmp/hosted-api.d.ts
```

Use the generated `paths` type for endpoint parameters and responses. For
browser request headers use `Omit<Operation["parameters"]["header"], "Origin">`
where `Operation` is the selected write operation. Browsers send that header
automatically.

[Deployment](hosted-deployment.md) covers the two services that back this contract.
Serve the hosted client at `/` on the same HTTPS origin. Route `/api/` and
`/openapi.json` to the backend.
The existing [local UI](web-interface.md) uses a separate single-operator session.
A hosted client must select a workspace.

## Login and permissions

1. Navigate to `GET /api/auth/login` in the top-level window. The configured
   OpenID Connect provider redirects to `/api/auth/callback`. A successful
   callback sets the session cookie and redirects to `/`. If it returns 403,
   show an access message and stop. Closed registration requires prior
   approval of the subject ID for new accounts.
2. Fetch `GET /api/session` with same-origin cookies. Keep `csrf_token` in memory.
   Use `account_id` and one of the returned `workspaces[].project_id` values
   to partition all client state. Never send an acting account or executor ID.
3. Prefix every workspace route below with `/api/workspaces/{project_id}`.
   Read `GET /session` there for the current role, spending rights, feature flags,
   versioned presets and duration limits. Hide paid controls when the corresponding
   flag is off. An empty preset list during a rollout still permits library reads.
4. Send JSON and `X-Podgen-CSRF` on every POST and PUT. Browser requests must
   originate from the configured HTTPS site. The browser supplies `Origin`.
   The request limit is 256 KiB. Do not cache private responses in a service worker.
5. `POST /api/auth/logout` ends this session. Add `?everywhere=true` to end
   all sessions of the account. On logout, account change or lost access,
   stop the player and clear pending actions, private views and in-memory tokens.
   Previously admitted work remains bound to its initiating membership.

| Operation | Viewer | Editor | Owner |
| --- | --- | --- | --- |
| Browse, read, listen, download and inspect findings | Yes | Yes | Yes |
| Save shows, prepare episodes or previews, archive, pause, cancel a queued preview, accept a master | No | Yes | Yes |
| See funding, request quotes and authorize paid work | No | With `can_spend` | Yes |
| List and change members | No | No | Yes |

Workspaces share their library across members. The operator audit records who
initiated each action. No customer role grants access to private archives,
unfiltered model output, support tools or supplier credentials.

Owners list `GET /members?after=…` and use `PUT /members/{account_id}` for
another existing account. Use the ID that person sees in their own session.
Send `role` (`editor`, `viewer` or null to revoke), `can_spend` and
`expected_revision`. Use zero only for first access. Reinstating a member
requires the revision of the revoked row. A change invalidates outstanding
consent under the old grant, even if the same role is later restored.

## Create and price a recording

Use `GET /shows` and `POST /shows`. Supply a new `show_id` UUID, `name`,
`audience`, `preset_id` and `preset_hash` from the selected workspace preset.
Omitting `cast` uses its default hosts. To update, PUT the complete body to
`/shows/{id}` with `expected_revision` in place of `show_id`. A recording pins
one show revision. Editing the show affects future recordings.

For a new episode, POST the same body first to `/episodes/start/quote` and
then to `/episodes/start`. The client generates `run_id` once and retains
it until the outcome is known. A minimal body looks like this.

```json
{
  "run_id": "7d38e632-68a8-4d41-a687-fab476082dc4",
  "show_id": "3bd00eb1-5509-4c27-97d1-598ad41666c3",
  "show_revision": 1,
  "topic": "How did the first transatlantic telegraph cables work?",
  "minutes": 30,
  "knowledge_cutoff": "2026-01-01"
}
```

Use the actual show ID and revision. Minutes are a target. Apply the preset's
`min_minutes`, `max_minutes`, `max_research_jobs` and optional
`long_episode_limits` when displaying offers. A dialogue can specify
`storyteller_id`. To save a prepared assignment without queuing work, use
`POST /episodes` instead and later submit a `run` command.

A quote has no side effects on the wallet. Show `total_credits`,
`already_held_credits`, `additional_hold_credits` and `available_credits`.
New workspaces start with zero credits. If `additional_hold_credits` exceeds
`available_credits`, disable confirmation and direct the user to the operator
for [funding](workspace-funding.md#operator-procedures). Refresh `GET /funding`
and the quote after a credit or a concurrent `409 insufficient_available_credits`.
After confirmation send the returned `quote_hash` in `X-Podgen-Quote` on the
action. The server checks the grant, request, price and available credits
again and reserves the amount in the same transaction as enqueueing.

On a lost response retry **the same request with the same ID and quote**.
Reuse of an ID for different work conflicts. For changed terms get a new
quote and fresh consent. Never retry an ambiguous provider submission on
the user's behalf. A 202 confirms queue admission. Use `GET /funding` for
balances and the ledger, passing `next_before` back as `before` for older
entries. Credits are integer units. Checkout is disabled.

## Progress and actions

Fetch `GET /episodes/{run_id}`. While `active` is true, poll with backoff and
pause polling when the page is hidden. Use `phase` and `status` for production
progress. `command_status`, `command_error` and `command_id` describe the most
recent action. A worker may release its slot while waiting for research.
`worker_available` is a point-in-time signal. A queued command can survive a
worker restart. Do not infer completion from an idle worker.

- `GET /episodes` accepts `category`, `show`, `search` and `before`. Pass
  `next_cursor` as `before` without changing filters. Archived items have
  their own category. PUT `{"archived":true}` to `/episodes/{run_id}/archive`
  to hide an item from the main list. This keeps its history and active work.
- Under `/episodes/{run_id}`, read `/history` newest first. To go further back
  pass the last revision as `before`. Use `/plan`, `/script` and `/sources`
  for public projections. Plan and script can be null while being prepared.
- POST `/pause` with `expected_command_id` equal to the latest ID, including
  null if there has been no command. A queued production command is cancelled.
  Running work stops at a safe boundary and records any late receipt.

Use a new `command_id` UUID per decision with `operation`, `expected_revision`
from the episode and a meaningful `reason`. For paid commands use
`POST /episodes/{run_id}/commands/quote`, then
`POST /episodes/{run_id}/commands` with the same body and quote header.

| Operation | When to use it |
| --- | --- |
| `run` | Start a previously prepared episode. |
| `resume` | Continue paused or interrupted work. Review both error fields first. |
| `continue_budget` | Only if `budget_stop.can_continue`. Send `budget_stop_id` from `budget_stop.stop_id`. The server owns the supplier limit. |
| `repair` | Send the unique, listener-confirmed `candidate_ids` together for this revision. |
| `accept` | Submit directly without a quote after listening to the assembled, verified master. |

After `episode_research_invalid_poll_response`, the worker stops automatic
polling. Use `resume` to check the same provider job again. This keeps the
original paid submission and does not consume another research allowance.

After `episode_audio_verification_provider_rejected`, the service permits
one explicit `resume` with `retry_recognition: true` and a nonempty `reason`.
Quote this decision separately. It sends the stored recording for recognition
again. A second refusal, an exhausted limit or `provider_outcome_unknown`
requires operator review. Keep outstanding amounts visible until reconciled.

## Voices and previews

`GET /casting` returns suggestions. Use `GET /voices?preset={id}` with
`search` and `cursor`, or `GET /voices/{voice_id}?preset={id}`. Play the
returned `sample_url` when available. These samples are prepublished.

1. POST `/auditions/prepare` with `preset_id`, `preset_hash`, `audience`,
   `cast` and optionally `context_id` for a draft. Preparation can return a
   previously completed recording or a job started by a teammate. Check
   `has_audio` and `status`. Poll a `queued` or `running` preview by ID.
   A `failed` preview requires operator inspection.
2. For `prepared`, `cancelled` or `interrupted` under `/auditions/{id}`,
   POST `{"confirmation":"…"}` to `/quote` and `/start` with the latest
   confirmation and send the quote header on start. A preview uses its own slot.
   If synthesis already returned a complete recording, the worker can finish
   local processing without calling the models again. Stop on
   `preview_charge_unresolved` and request operator review.
3. Read the preview by ID or list `GET /auditions` using `context_id` and
   `before`. Play `/audio` when ready. To cancel queued work, POST the
   confirmation to `/cancel`. Refetch after interruption or cancellation.
   Changed confirmation requires new consent.

## Listen, repair and export

Keep the episode `revision` with player and review state. Under
`/episodes/{run_id}`, send `?revision={revision}` to `/audio`, `/media`,
`/findings` and downloads. `/media` returns the digest, duration, normalized
peaks and timed utterances. Some timestamps can be null. On a revision
change discard stale selections and obtain the new master before acting.

Use cookie-authenticated audio URLs directly. GET and HEAD support byte ranges,
`If-Range` with the exact ETag, 206 and 416. Recheck episode state on an
interrupted stream. Add `&download=true` to the audio URL for an attachment.
After acceptance, `/download/script` returns plain text and
`/download/acceptance` returns the acceptance record and audio digest.

Use the returned findings revision as `expected_revision`. Listen before
confirming a discrepancy. Check `matches_current_master`, `can_repair` and
`max_repair_candidates` before offering a batch. The quote is authoritative.
After replacement the original timings are historical. Only the most recent
batch can receive another take when `can_repair_new_takes` allows it.

For a failed or interrupted repair the last command's `command_candidate_ids`
in episode detail identify the original selection. Keep the same batch when
recovering a submitted repair. After `episode_repair_provider_rejected` or
`episode_repair_asr_provider_rejected`, get a new quote for `repair` with
a new command ID, those findings, a reason and `retry_repair: true`. Ask
the user to confirm. Only the refused step may be sent again. If the
localization service refused the recording, the original synthesis is reused.
A lost browser response still calls for the original command ID and body.
Stop on an unknown outcome. A second refusal still appears as a provider
rejection on the command. A further quote returns HTTP 409 with
`episode_repair_retry_exhausted`.

## Errors

JSON errors expose `code` and optional `fields` with `field` and `message`.
Range failures may have an empty body. Render responses as untrusted text.
If a job reports `provider_unavailable`, keep the order ID and wait for the
operator to restore service. Get a new quote before confirming an interrupted
job. Its earlier hold may have been released before the first paid request.

| HTTP | Client action |
| --- | --- |
| 400, 413, 422 | Correct the request, size or field errors before retrying. |
| 401 | Obtain a new session. |
| 403, 404 | Refresh session and workspace permissions. Clear inaccessible resources. |
| 409 | Check the code. Reload on revision or command conflict. Requote changed offers. Insufficient credits require funding. |
| 429, 503 | Respect `Retry-After`. Reuse the exact operation if transmission was interrupted. |
| 500 or a broken connection | Read current state and reconcile the original ID before another decision. |
