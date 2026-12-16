"""Hosted startup. Operator diagnostics never include payloads, URLs or exception messages."""

import json
import logging
import re
from contextlib import contextmanager
from ipaddress import ip_network

from podgen.domain.errors import ContractError

from .status import database_ready


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Do not format arbitrary library messages, exception chains or ASGI scopes.
        event = dict(level=record.levelname, component=record.name.split(".")[0])
        if record.name.startswith("podgen.web.") and isinstance(record.msg, str):
            candidate = record.msg.split("%")[0].strip().rstrip("=(")
            if re.fullmatch(r"[a-zA-Z0-9 _-]{1,80}", candidate):
                event["event"] = candidate
            if record.args and isinstance(record.args, tuple) and len(record.args) == 1:
                kind = record.args[0]
                if isinstance(kind, str) and re.fullmatch("[A-Za-z_]{1,80}(?:Error|Exception|Timeout)", kind):
                    event["error"] = kind
        if record.exc_info:
            event["error"] = record.exc_info[0].__name__
        if "event" not in event:
            event["event"] = "service_diagnostic"
            event["source"] = f"{record.module}:{record.lineno}"
        return json.dumps(event, separators=(",", ":"))


def configure_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter())
    logging.basicConfig(handlers=[handler], level=logging.WARNING, force=True)
    logging.getLogger("podgen.web").setLevel(logging.INFO)


def service_arguments(parser):
    parser.add_argument("--config", required=True)
    parser.add_argument("--env-file")
    parser.add_argument("--enable-paid-actions", action="store_true")
    parser.add_argument("--enable-paid-previews", action="store_true")
    parser.add_argument("--status-host", default="127.0.0.1", help="Private hosted probes and metrics only")
    parser.add_argument("--status-port", type=int, default=8101)


def trusted_proxy(value):
    """Accept only explicit proxy peers or subnets. A wildcard trusts browser-supplied headers."""
    if not value:
        raise ContractError("trusted_proxy_required")
    try:
        networks = [ip_network(item.strip()) for item in value.split(",")]
    except ValueError:
        raise ContractError("invalid_trusted_proxy") from None
    if any(item.prefixlen == 0 for item in networks):
        raise ContractError("invalid_trusted_proxy")
    return ",".join(str(n.network_address) if n.num_addresses == 1 else str(n) for n in networks)


def validate_services(database, objects):
    if not database_ready(database):
        raise ContractError("hosted_database_unavailable")
    # One signed check at process startup, never a per-request bucket listing.
    objects.client.head_bucket(Bucket=objects.bucket)


@contextmanager
def startup_guard():
    """Do not send secrets from Pydantic, SQL or SDK diagnostics to container logs."""
    try:
        yield
    except Exception as error:
        kind = error.code if isinstance(error, ContractError) else type(error).__name__
        if not re.fullmatch(r"[A-Za-z_0-9]{1,100}", kind):
            kind = "invalid_configuration"
        raise SystemExit(f"Podgen service startup failed ({kind})") from None
