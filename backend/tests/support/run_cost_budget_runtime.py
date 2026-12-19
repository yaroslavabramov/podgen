"""Shared run cost budget runtime test inputs and helpers."""

from podgen.domain import cost_budget


def fixed_input_size(monkeypatch):
    """Match the test provider's 100 tokens on both initial and continued tool turns."""
    from podgen.runtime.editorial import accounting

    monkeypatch.setattr(accounting, "input_size", lambda body, prefix=None: accounting.InputSize(100, 100))


def expected_cost(provider):
    # The local double reports 100 uncached input and 100 output tokens per response.
    rates = cost_budget.RATES
    return sum(
        int(100 * float(rates[body["model"]]["input"]) + 100 * float(rates[body["model"]]["output"]))
        for body in provider.requests
    )


def spent(journal, run_id):
    journal.execution.invalidate()
    return journal.execution.current_head(run_id)["accounting"].get(cost_budget.FIELD, 0)
