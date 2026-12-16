"""One paid submission per immutable commission; resume polls the known job."""

import os

from podgen.domain.canonical import canonical_bytes, digest
from podgen.domain.errors import Conflict, ContractError

from .commission import LineResearchRequired, authorized, now
from .commission import approve as approve
from .commission import manifest as manifest
from .contracts import EXA_AGENT, TERMINAL_STATUSES, ResearchConfig
from .material import report
from .projection import apply_receipt, intent_head
from .provider import prepare as prepare_request
from .receipt import metadata
from .state import head, latest, status


def prepare(journal, config):
    if journal.run_id != config.run_id:
        raise ContractError("hosted_research_run_mismatch")
    with journal.lock():
        existing = journal.get("manifest")
        raw = config.model_dump(mode="json")
        if existing:
            if existing["config"] != raw:
                raise Conflict("hosted_research_run_input_changed")
            return existing
        episode = None
        if config.episode_spec_ref:
            if config.episode_spec_ref.kind != "EpisodeSpec":
                raise ContractError("hosted_research_episode_spec_ref_required")
            episode = journal.repo.get(journal.project, config.episode_spec_ref).payload
            if episode["source_mode"] != "open_web":
                raise ContractError("hosted_research_open_web_not_authorized")
        request = prepare_request(config)
        manifest = dict(
            contract="hosted-research-manifest/2",
            config=raw,
            episode_spec=episode,
            request=request,
            request_hash=digest(request),
            request_blob=journal.blob(canonical_bytes(request)),
            created_at=now(),
        )
        journal.create_manifest(manifest)
        return manifest


def process(journal, current, *, projection=None):
    key, value = current
    if value["status"] != "completed":
        return status(journal, projection=projection)
    records = journal.for_generation().get_many(("result", key + ":receipt"))
    if "result" in records:
        return status(journal, projection=projection)
    material = report(value)
    receipt = records[key + ":receipt"]
    journal.put(
        "result",
        dict(
            contract="hosted-research-result/1",
            provider_job_id=value["id"],
            manifest_ref=journal.ref("manifest").model_dump(mode="json"),
            receipt_ref=journal.ref(key + ":receipt").model_dump(mode="json"),
            raw_response_blob=receipt["raw_response_blob"],
            report_text_blob=journal.blob(material.pop("text").encode(), "text/markdown"),
            material=material,
            usage=value.get("usage"),
            status="completed",
            cost_usd=None,
            cost_basis="provider_invoice_not_available",
        ),
    )
    return status(journal, projection=projection)


def advance(journal, provider, *, operation="resume", approval_if_missing=None, exa_factory=None):
    if operation not in ("resume", "cancel", "reprocess"):
        raise ValueError("invalid_research_operation")
    with journal.lock():
        # The job ID and every report input must still be usable for generation.
        # Preserve the original archive writer for receipts arriving after dispatch.
        inputs = journal.for_generation()
        with inputs.read_operation():
            value = authorized(inputs, approval_if_missing, hosted_only=True)
            exa = value["request"].get("kind") == EXA_AGENT
            if exa and exa_factory is None:
                raise LineResearchRequired()
            if exa and operation == "cancel":
                raise ContractError("exa_agent_cancel_unsupported")
            saved = journal.ensure_job(head(inputs, locked=True))
            if inputs.get("result") and operation != "reprocess":
                return status(inputs, projection=saved)
            current = latest(inputs, projection=saved)
        finish = process
        if exa:
            agent = exa_factory(journal, ResearchConfig.model_validate(value["config"]).profile)
            provider, finish = agent.client, agent.finish
        if operation == "reprocess":
            if not current or current[1]["status"] != "completed":
                raise ContractError("hosted_research_no_completed_receipt")
            return finish(journal, current, projection=saved)
        if current and current[1]["status"] in TERMINAL_STATUSES:
            return finish(journal, current, projection=saved)
        if not current and saved["exchanges"]:
            return status(journal, projection=saved)  # Unknown submit outcome never triggers another POST.
        if operation == "cancel" and not current:
            raise ContractError("hosted_research_cancel_requires_known_job")
        profile = ResearchConfig.model_validate(value["config"]).profile
        credential = os.environ.get(profile.credential_env)
        if not credential:
            return {**status(journal, projection=saved), "operation_error": "credential_missing"}
        action = "cancel" if operation == "cancel" else "get" if current else "submit"
        from podgen.domain.dispatch import publishing

        key = f"exchange:{saved['exchanges'] + 1}"
        submitting = intent_head(saved, action)
        with publishing("hosted_research_" + action, str(journal.run_id)):
            journal.exchange(
                key + ":intent",
                dict(
                    operation=action,
                    created_at=now(),
                    manifest_ref=journal.ref("manifest").model_dump(mode="json"),
                    approval_ref=journal.ref("approval").model_dump(mode="json"),
                    provider_job_id=current[1]["id"] if current else None,
                ),
                saved,
                submitting,
            )
        request = value["request"]
        if action == "submit":
            response = provider.submit(request, credential)
        else:
            response = getattr(provider, action)(request, current[1]["id"], credential)
        receipt = metadata(journal, key, response)
        captured, decoded = apply_receipt(submitting, key, receipt, response.body)
        fee = agent.bind_fee(journal, key, request, decoded[1]) if exa and decoded else None
        journal.exchange(key + ":receipt", receipt, submitting, captured, response.body, fee)
        updated = decoded or latest(inputs, projection=captured)
        if updated:
            result = finish(journal, updated, projection=captured)
        else:
            result = status(journal, projection=captured)
        if (
            not response.complete
            or response.error
            or response.status_code is None
            or response.status_code >= 300
        ):
            result["operation_error"] = response.error or f"http_{response.status_code}"
        return result
