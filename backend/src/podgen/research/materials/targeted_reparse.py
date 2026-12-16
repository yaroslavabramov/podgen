"""Version local interpretation of saved research without replacing the paid archive."""

from podgen.sources.material_requests import MaterialResolution

from .targeted_resolution import VERSION as VERSION

REPARSE_ERRORS = {
    "targeted_research_invalid_answer",
    "targeted_research_quote_not_in_source",
    "targeted_research_evidence_unavailable",
    "targeted_research_invalid_evidence_url",
    "targeted_research_evidence_not_retained",
}


def cached_result(store, key, name, arguments, *, delivery=None, saved=...):
    from .report_navigation import KEY, validate

    validate(delivery)
    result_key = key + ":result"
    if saved is ...:
        saved = store.get(result_key)
    targeted = (
        name == "request_research" and arguments.get("research_contract") == "targeted-script-context/1"
    )
    if targeted and delivery is not None and saved and saved.get(KEY) != delivery:
        result_key = key + ":delivery:" + delivery + ":result"
        return result_key, _derived(store, key, result_key, delivery)
    if (
        name == "request_research"
        and arguments.get("research_contract") == "targeted-script-context/1"
        and saved
        and saved.get("status") in ("unresolved", "unavailable")
        and saved.get("error") in REPARSE_ERRORS
        and saved.get("validation_contract") != VERSION
    ):
        result_key = key + ":validation:" + VERSION + ":result"
        saved = _derived(store, key, result_key, VERSION)
    return result_key, saved


def _derived(store, key, result_key, contract):
    from podgen.domain.errors import ContractError

    saved = store.get(result_key)
    if saved is None:
        return None
    if (
        saved.get("contract") != contract
        or saved.get("original_result_ref") != store.ref(key + ":result").model_dump(mode="json")
        or not isinstance(saved.get("result"), dict)
    ):
        raise ContractError("targeted_research_reparse_provenance_mismatch")
    return saved["result"]


def save_result(store, key, result_key, result):
    from .report_navigation import KEY

    if result_key != key + ":result":
        store.put(
            result_key,
            dict(
                contract=result.get(KEY, VERSION),
                original_result_ref=store.ref(key + ":result").model_dump(mode="json"),
                result=result,
                operation="local_reparse_of_retained_research",
            ),
        )
    else:
        store.put(result_key, result)


def resolve_saved(resolver, store, key, arguments, guard):
    """Read the original completed child directly; never reconstruct its request."""
    from uuid import UUID

    from podgen.domain.errors import ContractError
    from podgen.research.hosted.journal import ResearchJournal
    from podgen.sources.material_requests import MaterialResolution

    from .targeted_resolution import resolve

    handoff = store.get(key + ":handoff")
    if not handoff or handoff.get("contract") != "targeted-research-handoff/2":
        raise ContractError("targeted_research_reparse_handoff_missing")
    child = ResearchJournal(store.repo, store.project, UUID(handoff["child_run_id"]))
    manifest, result = child.get("manifest"), child.get("result")
    if (
        not manifest
        or manifest.get("request_hash") != handoff["request_hash"]
        or not result
        or result.get("status") != "completed"
    ):
        raise ContractError("targeted_research_reparse_binding_mismatch")
    guard()
    resolution = resolve(resolver, store, key, child, arguments, guard)
    original = store.get(key + ":result")
    if "research_order_id" in original:
        return MaterialResolution(
            dict(resolution.result, research_order_id=original["research_order_id"]), resolution.admissions
        )
    return resolution


def recover_saved(resolver, run_id, key, guard):
    """Explicit local upgrade, without invoking commission(), prepare() or hosted research.

    The caller opts in on a copy or current material scope. Historical requests,
    reviews and the original result remain unchanged; only an admission and its
    derived delivery receipt are appended.
    """
    from podgen.domain.errors import ContractError

    from .report_navigation import VERSIONS

    if resolver.report_delivery not in VERSIONS:
        raise ContractError("research_report_delivery_opt_in_required")
    guard()
    store = resolver.store(run_id)
    with store.checkout(guard=guard):
        handoff = store.get(key + ":handoff")
        if not handoff or store.get(key + ":result") is None:
            raise ContractError("research_report_delivery_saved_result_missing")
        arguments = dict(research_contract="targeted-script-context/1", question=handoff["question"])
        result_key, saved = cached_result(
            store, key, "request_research", arguments, delivery=resolver.report_delivery
        )
        if saved is not None:
            guard()
            return MaterialResolution(saved, store.catalog.snapshot(guard))
        resolution = resolve_saved(resolver, store, key, arguments, guard)
        guard()
        save_result(store, key, result_key, resolution.result)
        return resolution
