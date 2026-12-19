"""Reuse completed research before commissioning work, with separate shared-order receipts."""

from uuid import UUID

from podgen.domain.canonical import digest
from podgen.sources.material_requests import MaterialResolution

from .orders import KEY, VERSION, commission
from .research_requests import resolve_research


def resolve(resolver, store, call_key, arguments, operation_id, guard, saved):
    key = call_key
    order = commission(resolver, arguments, guard) if KEY in arguments else None
    if order:
        key = "material-research-order:" + order["identity"]
        store.put(
            call_key + ":order",
            dict(contract=VERSION, research_order_id=order["identity"], operation_id=order["operation_id"]),
        )
        arguments, operation_id = order["arguments"], UUID(order["operation_id"])

    result_key = key + ":result"
    if order:
        with store.read_operation():
            saved = store.get(result_key)
    if saved is None:
        resolution = resolve_research(resolver, store, key, arguments, operation_id, guard)
        saved = resolution.result
        if order:
            saved = dict(saved, research_order_id=order["identity"])
        if saved.get("status") == "pending":
            return MaterialResolution(saved, resolution.admissions)
        store.put(result_key, saved)
        admissions = resolution.admissions
    else:
        admissions = store.catalog.snapshot(guard)
    if order:
        guard()
        store.put(
            call_key + ":order-result:" + digest(result_key),
            dict(
                contract=VERSION,
                research_order_id=order["identity"],
                result_ref=store.ref(result_key).model_dump(mode="json"),
            ),
        )
    return MaterialResolution(saved, admissions)
