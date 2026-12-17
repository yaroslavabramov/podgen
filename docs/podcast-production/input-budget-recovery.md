# Writing limits and continuation

## Episode spending

The writing run records a USD ceiling and model rates. Each stage group has a
cumulative share of that ceiling. A new research round inherits the remaining
amount. Hosted episodes use the server configuration.

Before sending a request, the worker estimates its input locally and reserves
the estimated input cost, the model output allowance and applicable tool costs.
The provider response supplies actual usage. An explicit rejection before
generation releases the reservation. An uncertain outcome retains it.
Actual cost can exceed the estimate. The next submission uses the updated total.

A refusal before dispatch saves the required reservation in the step. The worker
records the stage, spending, limit, minimum amount for continuation and stop ID
in the episode. The API reads that snapshot when displaying the episode and
when accepting a command. A hosted user can continue if the configured ceiling
covers the next request and spending is enabled. The worker checks the current
stop ID before applying the increase.

For a local run, a larger limit can be supplied with the refused invocation ID.

```sh
resume --run-id RUN_UUID --retry-total-input-budget REFUSED_INVOCATION_UUID --max-total-usd 8
```

## Local input limits

The CLI can raise a per-request input limit after local refusal. The allowance
applies to the blocked request and its retries. The next tool turn uses its
own limits. Model capacity and output limits still apply.

```sh
resume --run-id RUN_UUID --retry-input-budget REFUSED_INVOCATION_UUID \
  --max-visible-bytes 262144 --max-input-tokens 65536
```

Unpriced local runs use token ceilings. The corresponding CLI option is
`--retry-total-input-budget REFUSED_INVOCATION_UUID --max-total-input-tokens N`.
