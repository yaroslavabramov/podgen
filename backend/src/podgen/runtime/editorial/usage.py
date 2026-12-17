"""Conservative input counts and known output usage/reservations across every physical attempt."""

from .provider_rejections import refused_without_generation


def unsent_without_generation(row):
    from .local_readmission import KIND

    return row.get("attempt_kind") == KIND or (
        row["status"] == "validation_failed"
        and not row.get("submitted")
        and row.get("failure_code")
        in (
            "role_visible_byte_budget_exceeded",
            "role_input_token_budget_exceeded",
            "run_token_budget_exceeded",
            "run_cost_budget_exceeded",
        )
    )


def attempt_usage(journal, row, output_reservation, *, manifest=None):
    from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY
    from podgen.runtime.requests.source_tool_contract import applies

    from .local_readmission import KIND

    if row.get("attempt_kind") == KIND:
        return dict(input=0, output=0)

    if row["status"] == "completed" and row["input_tokens"] is not None and row["output_tokens"] is not None:
        return dict(input=row["input_tokens"], output=row["output_tokens"])
    if row["operation_kind"] == "role" and applies(
        row["stage"], (manifest if manifest is not None else journal.manifest(row["run_id"])).get(TOOL_KEY)
    ):
        from .model_turns import usage

        value = usage(journal, row, output_reservation)
        return dict(input=value["input"], output=value["output"])
    if unsent_without_generation(row) or refused_without_generation(row):
        return dict(input=0, output=0)
    return dict(
        input=row["input_tokens"] or 0,
        output=row["output_tokens"] if row["output_tokens"] is not None else output_reservation,
    )


def prior_attempt_usage(journal, invocation, profile, *, manifest=None):
    if invocation["attempt_index"] == 0:
        return dict(input=0, output=0)
    if manifest is None:
        manifest = journal.manifest(invocation["run_id"])
    prior = [
        attempt_usage(journal, row, profile.output_limit, manifest=manifest)
        for row in journal.attempts(invocation["run_id"], invocation["stage"])
        if row["attempt_index"] < invocation["attempt_index"]
    ]
    return {key: sum(row[key] for row in prior) for key in ("input", "output")}
