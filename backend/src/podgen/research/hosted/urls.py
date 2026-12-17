"""Transport identity of a research document, shared by readers and acquisition."""

from urllib.parse import urlsplit, urlunsplit

from podgen.domain.dispatch import is_hosted
from podgen.domain.errors import ContractError
from podgen.sources.acquisition.network import validate_destination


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


def same_document(reported_url, canonical):
    try:
        return document_url(reported_url) == canonical
    except (ValueError, ContractError):
        return False
