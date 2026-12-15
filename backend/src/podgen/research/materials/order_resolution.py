"""Reuse completed research before commissioning work, with separate shared-order receipts."""

from uuid import UUID

from podgen.domain.canonical import digest
from podgen.sources.material_requests import MaterialResolution

from .orders import KEY, VERSION, commission
from .research_requests import original_run, resolve_research
from .targeted_reparse import cached_result, resolve_saved, save_result


def resolve(resolver, store, call_key, arguments, operation_id, guard):
    key = call_key
    order = commission(resolver, arguments, guard) if KEY in arguments else None
    if order:
        key = "material-research-order:" + order["identity"]
        store.put(
            call_key + ":order",
            dict(contract=VERSION, research_order_id=order["identity"], operation_id=order["operation_id"]),
        )
        arguments, operation_id = order["arguments"], UUID(order["operation_id"])

    # Lookup and request configuration share a snapshot. Preparing the child
    # may publish a manifest, so its result is always read after that boundary.
    with store.read_operation():
        result_key, saved = cached_result(
            store, key, "request_research", arguments, delivery=resolver.report_delivery
        )
        if saved is None and result_key == key + ":result":
            parent = original_run(resolver, store).get("manifest")["config"]
    if saved is None:
        if result_key != key + ":result":
            resolution = resolve_saved(resolver, store, key, arguments, guard)
        else:
            resolution = resolve_research(resolver, store, key, arguments, operation_id, guard, parent=parent)
        saved = resolution.result
        if order:
            saved = dict(saved, research_order_id=order["identity"])
        if saved.get("status") == "pending":
            return MaterialResolution(saved, resolution.admissions)
        save_result(store, key, result_key, saved)
        admissions = resolution.admissions
    else:
        admissions = resolver.restore(run_id=store.run_id, guard=guard)
    if order:
        guard()
        # Parsing upgrades are append-only. A receipt retains its exact delivery.
        store.put(
            call_key + ":order-result:" + digest(result_key),
            dict(
                contract=VERSION,
                research_order_id=order["identity"],
                result_ref=store.ref(result_key).model_dump(mode="json"),
            ),
        )
    return MaterialResolution(saved, admissions)
