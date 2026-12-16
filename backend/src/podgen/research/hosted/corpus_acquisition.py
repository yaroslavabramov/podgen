"""Acquire the complete reported corpus, retaining URL aliases and reusable outcomes."""

from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from pydantic import Field

from podgen.domain.contracts.common import ArtifactRef, Contract
from podgen.domain.contracts.evidence import SourceRights
from podgen.domain.dispatch import is_hosted
from podgen.domain.errors import ContractError
from podgen.sources.acquisition.network import validate_destination
from podgen.sources.acquisition.service import acquire_source

from .corpus_documents import acquire_documents


class CorpusAcquisition(Contract):
    profile_ref: ArtifactRef
    rights: SourceRights
    reuse_selection_ids: list[UUID] = Field(default_factory=list)


def document_url(url):
    """Only normalize transport-equivalent parts; preserve path, query and their case."""
    if is_hosted():
        validate_destination(url)
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ContractError("research_invalid_source_url")
    host = parsed.hostname.lower()
    if ":" in host:
        host = "[" + host + "]"
    port = parsed.port
    if port and (parsed.scheme, port) not in (("http", 80), ("https", 443)):
        host += ":" + str(port)
    return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", parsed.query, ""))


def canonical_url(url):
    try:
        return document_url(url) if url else None
    except (ValueError, ContractError):
        return None


def reusable_outcomes(journal, config):
    result = {}
    roots = [f"source-acquisition:{identity}" for identity in config.reuse_selection_ids]
    saved = (
        journal.get_many([root + suffix for root in roots for suffix in (":selection", ":result")])
        if roots
        else {}
    )
    for root in roots:
        selection, previous = saved.get(root + ":selection"), saved.get(root + ":result")
        if not selection or not previous:
            raise ContractError("research_missing_reusable_source_selection")
        if selection["report_ref"] != journal.ref("result").model_dump(mode="json"):
            raise ContractError("research_reusable_selection_report_mismatch")
        settings = selection["selection"]
        if settings["profile_ref"] != config.profile_ref.model_dump(mode="json") or settings[
            "rights"
        ] != config.rights.model_dump(mode="json"):
            raise ContractError("research_reusable_selection_policy_mismatch")
        for row in previous["sources"]:
            if row["report_ref"] != selection["report_ref"]:
                raise ContractError("research_reusable_selection_report_mismatch")
            try:
                key = document_url(row["reported_url"])
            except (ValueError, ContractError):
                key = row["reported_url"]
            prior = result.get(key)
            # Do not replace a retained readable version with a failed later attempt.
            if prior is None or (
                prior["status"] != "available" and row["acquisition"]["status"] == "available"
            ):
                result[key] = row["acquisition"]
    return result


async def acquire_corpus(journal, operation_id, config, *, acquire=acquire_source):
    config = CorpusAcquisition.model_validate(config)
    with journal.lock():
        root = f"source-acquisition:{operation_id}"
        saved = journal.get_many(["result", root + ":result"])
        report = saved.get("result")
        if not report or report.get("status") != "completed":
            raise ContractError("hosted_research_sources_require_completed_report")
        reported = report["material"]["reported_sources"]
        occurrences = {}
        for item in reported:
            occurrences.setdefault(item["url"], []).append(item)
        urls = list(occurrences)
        journal.put(
            root + ":selection",
            dict(
                contract="complete-research-corpus/1",
                selection=dict(operation_id=str(operation_id), **config.model_dump(mode="json")),
                urls=urls,
                report_ref=journal.ref("result").model_dump(mode="json"),
            ),
        )
        previous = saved.get(root + ":result")
        if previous:
            return previous
        reusable = reusable_outcomes(journal, config)
        canonical_urls, documents = {}, {}
        for url in urls:
            try:
                canonical, valid = document_url(url), True
            except (ValueError, ContractError):
                canonical, valid = url, False
            canonical_urls[url] = canonical
            documents[canonical] = valid
        outcomes = await acquire_documents(journal, operation_id, config, root, documents, reusable, acquire)
        outputs = [
            dict(
                reported_url=url,
                document_url=canonical,
                report_ref=journal.ref("result").model_dump(mode="json"),
                reported_occurrences=occurrences[url],
                acquisition=outcomes[canonical],
                evidence_status="no_exact_citation_binding",
                version_relationship="later_fetch_not_proof_of_provider_read_bytes",
            )
            for url, canonical in canonical_urls.items()
        ]
        result = dict(
            contract="hosted-research-sources/2",
            selection_ref=journal.ref(root + ":selection").model_dump(mode="json"),
            sources=outputs,
        )
        journal.put(root + ":result", result)
        return result


def same_document(reported_url, canonical):
    try:
        return document_url(reported_url) == canonical
    except (ValueError, ContractError):
        return False
