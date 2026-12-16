"""Acquire saved versions of research URLs without rerunning successful fetches."""

from podgen.domain.acquisition import LEGACY_REQUEST, AcquisitionRequest, AcquisitionResult
from podgen.domain.dispatch import is_hosted
from podgen.sources.extraction.extract import DocumentExtractors

from .browser import BrowserSourceFetcher
from .flow import AcquisitionFlow, FetchStep
from .http import HttpSourceFetcher
from .network import _check_ssrf, validate_destination
from .stages import acquire_document, saved_extracted_text
from .store import AcquisitionStore


class StoredAcquisition(AcquisitionResult):
    """The acquisition journal owns this terminal result, including on replay."""


async def acquire_source(
    repo, project_id, request, *, fetcher=None, extractors=None, browser_fetcher=None, local_slot=None
):
    request = AcquisitionRequest.model_validate(request)
    store = AcquisitionStore(repo, project_id, request.operation_id)
    with store.lock():
        profile, saved = store.start(request)
        if saved is not None:
            return StoredAcquisition.model_validate(saved)
        if store.initial["request"] is not None:
            request = AcquisitionRequest.model_validate(store.initial["request"])
        try:
            # Hosted DNS belongs to the authorized fetch. Recovery from saved
            # bytes and a provider's already captured page need no live lookup.
            if is_hosted():
                validate_destination(request.url)
            else:
                _check_ssrf(request.url)
        except ValueError as error:
            result = StoredAcquisition(
                acquisition_record_ref=store.ref("request"),
                sources=[],
                status="failed",
                diagnostics=[type(error).__name__ + ":" + str(error)],
            )
            store.put("result", result.model_dump(mode="json"))
            return result
        flow = AcquisitionFlow(request, profile, store.ref("request"))
        store.completion = flow.candidate
        extractors = extractors or DocumentExtractors()
        while isinstance(step := flow.decide(), FetchStep):
            if step.role == "browser":
                transport = browser_fetcher or BrowserSourceFetcher()
            else:
                transport = fetcher or HttpSourceFetcher(
                    legacy=request.contract == LEGACY_REQUEST, identity=f"{request.operation_id}:{step.role}"
                )
            source = await acquire_document(
                store,
                request,
                profile,
                step.role,
                step.url,
                transport,
                extractors,
                headers=step.headers,
                local_slot=local_slot,
            )
            outcome = store.outcomes[step.role]
            text = store.texts.get(step.role)
            if step.role == "jina" and source and source.representation_refs and text is None:
                text = saved_extracted_text(store, source)
            flow.accept(step.role, outcome, text)
        result = StoredAcquisition.model_validate(flow.decide(), from_attributes=True)
        if store.completed is None:
            store.put("result", result.model_dump(mode="json"))
        elif store.completed != result.model_dump(mode="json"):
            raise RuntimeError("acquisition_terminal_result_mismatch")
        return result
