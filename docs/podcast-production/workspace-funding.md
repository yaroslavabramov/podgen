# Hosted workspace funding

A workspace owns a balance of whole credits. A member with a current spending
grant can authorize a purchase. Provider costs stay in a separate USD ledger.
The service has no checkout, automatic top-up, card refunds or default prices.

## Configure a tariff

Put the same `funding` object in the private hosted configuration of every API
and worker. See [FundingPolicy](../../backend/src/podgen/web/funding/policy.py)
for the exact schema. Keep the paid switches off while preparing the offer.
Every hosted preset must include `settings.audio_verification` so the customer
can review, accept and export the master. Replace unverified packs before
starting the API. Existing orders keep the configuration they purchased.

| Field | Operator decision |
| --- | --- |
| `tariff.version` | A new nonempty identifier for each published tariff |
| `tariff.episode_credits_per_minute` | Whole credits per requested minute, including automatic verification and retakes |
| `tariff.preview_credits` | Whole credits per completed preview |
| `tariff.repair_credits_per_candidate` | Whole credits per selected finding on the current master |
| `limits.max_minutes`, `max_research_jobs` | Maximum assignment duration and number of distinct research jobs |
| `limits.max_writing_total_usd`, `max_audio_usd`, `max_verification_usd` | Independent ceilings for writing including extensions, synthesis and recognition |
| `limits.max_preview_usd` | Combined preview writing budget and synthesis reservation |
| `limits.max_repair_candidates`, `max_repair_usd` | Size and combined synthesis plus localization budget per repair |
| `limits.max_commands_per_workspace_day` | New paid authorizations per UTC day, including resumptions |
| `limits.max_dispatches`, `variable_costs` | Maps from each enabled action to maximum submissions per purchase and USD exposure per submission |

Use positive integers for quantities and tariff rates. Enter dollar amounts as
positive decimal strings with up to nine fractional digits. Both maps must
authorize every action needed by a purchase. The supported keys are
`model_submit`, `hosted_research_submit`, `exa_contents`, `line_research_submit`,
`audio_submit`, `audio_recognition`, `audio_replacement` and `audio_localization`.

Set allowances from the actual provider profiles. Include the maximum model
output, context, potential cache writes and search charges. Check the longest
supported episode against the configured recognition rate. Budget separate
headroom for automatic retakes. Set provider-side quotas for variable services.
A research invoice or search fee can exceed an estimate. Choose the commercial
credit value and rates only after checking those costs and the desired margin.

Enable `--enable-paid-actions` and/or `--enable-paid-previews` on both processes
once the configured offers and worker capacity have been verified. To stop new
spend across replicas, read `python -m podgen.platform_setup_cli spending-status`
then use `pause-spending` with `--expected-revision`, `--operator` and `--reason`.
Use `resume-spending` with the new revision to reopen. An already committed
provider submission may finish. Polling, receipt capture and settlement continue.

## Quote and settlement

All paths below are relative to `/api/workspaces/{project_id}`. POST the same
validated body to the quote and purchase endpoints using the authenticated session
and CSRF token. Show the total, existing hold and additional credits required.
Send the returned `quote_hash` in `X-Podgen-Quote` on the purchase.

| Quote | Purchase |
| --- | --- |
| `/episodes/start/quote` | `/episodes/start` |
| `/episodes/{run_id}/commands/quote` | `/episodes/{run_id}/commands` |
| `/auditions/{audition_id}/quote` | `/auditions/{audition_id}/start` |

For an episode, choose `minutes` within the preset's `min_minutes` and
`max_minutes` from GET `/session`. At or above `long_episode_limits.min_minutes`,
the server selects the long offer automatically. Omit `max_research_jobs` for
the applicable allowance or request a smaller positive number. The quote binds
the effective assignment. A policy change that alters the offer before purchase
requires a new quote even if the displayed credit price stays the same.

Retry a lost response with the same request, identifiers and quote. A changed
offer requires fresh consent. A cancelled or interrupted preview also needs the
latest confirmation. The queue row and hold commit together. Resume and budget
continuation preserve the accepted episode price and reuse an existing hold.
Acceptance is free. GET `/funding` returns the balance, holds and up to 50 credit
entries. Pass `next_before` as `before` for the next page.

A durable assembly, completed preview or matching repaired master captures the
hold once. Expiry after publication recovers that charge without repeating work.
Failure or cancellation releases it when delivery is known to have failed.
An interruption before the first paid dispatch releases the hold. Resuming
requires a fresh quote and credit check. Paused work, interruptions after
dispatch and uncertain outcomes can retain a hold. A price missing from a
completed provider response leaves a supplier reserve independently.

For Exa, a matched terminal response records the agent fee in the receipt
transaction. Extraction and page collection can fail after this point.
Reconciliation uses the recorded fee or the agent component of an older
report. Page charges belong to the corresponding Contents requests. Never
use the combined report amount as the price of the agent call.

### Continue a repair

Each selected finding belongs to one quoted batch on one exact master.
Once synthesis has been submitted, recover that batch with the same selection.
The initial quote allows one replacement and one localization per finding.
A confirmed refusal can authorize one additional delivery of the refused
step after [new consent](hosted-api.md#listen-repair-and-export).
The quote includes that extra exposure under the same provider limits.
It keeps the original customer price. Neither an ambiguous receipt nor an
older approval limited to one attempt authorizes a second delivery.

### Continue after a writing stop

When episode detail includes `budget_stop.can_continue=true`, quote a
`continue_budget` command with a new `command_id`. Copy the episode's
`revision` to `expected_revision` and `budget_stop.stop_id` to `budget_stop_id`.
Show the returned credit amounts before submitting the same command with
its quote. Hosted clients never select supplier budgets. The command grants
the operator's current total writing ceiling, rounded down to a microdollar.
It resumes the original writing run with its completed work intact.

The service checks the refused request against its recorded stage share,
model allowance and remaining dispatches. If the request cannot fit, the
worker releases a confirmed failed delivery's hold unless a dispatch is
uncertain. A later policy increase can enable a new quote at the original
episode price. The quote shows any newly required hold. Earlier stops retain
their existing holds until continuation or operator settlement.

## Operator procedures

Use a trusted host with `PODGEN_DATABASE_URL` or `PODGEN_DATABASE_URL_FILE`.
Every adjustment requires an operator, reason and fresh operation UUID. Reuse
that UUID only for an exact retry. The CLI prints JSON.

```sh
python -m podgen.treasury_cli credit --workspace "$PROJECT" --credits "$CREDITS" \
  --operation-id "$OPERATION" --operator "$OPERATOR" --reason "$REASON"
python -m podgen.treasury_cli balance --workspace "$PROJECT"
python -m podgen.treasury_cli usage --workspace "$PROJECT" --job "$COMMAND"
python -m podgen.treasury_cli reconcile --workspace "$PROJECT" --admission "$ADMISSION"
```

- `debit` accepts the same arguments as `credit` and can only use available funds.
  `refund` takes `--capture` with the original capture operation UUID in place of
  `--credits`. One full credit refund is permitted per capture.
- Add `--preview` to `usage` for an audition ID. Read `current_admission` and
  page through `next_offset` with `--offset`. For a terminal job, `reconcile`
  refreshes native evidence without provider calls. `measured` uses reported
  usage or fees, `estimated` uses local pricing and `confirmed` records an invoice.
  Keep `reserved_usd` as exposure for unresolved amounts.
- After verifying an invoice, use `confirm` with the adjustment flags,
  `--workspace`, `--admission`, `--action`, `--physical-id` from usage and
  `--usd` including zero for a verified no-charge. This leaves customer credits
  unchanged. Never guess a missing amount to unlock a retry.
- For an abandoned terminal job, `release` takes the adjustment flags,
  `--workspace` and `--admission`. It refuses active work, a proven delivery or
  an uncertain provider outcome. Use `refund` for a delivered purchase.

Back up PostgreSQL together with its object store. The funding migration refuses
to drop financial history once a workspace has a credit account.
