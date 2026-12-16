"""Bound work before parsing JSON or acquiring a database connection.

The edge owns fleet-wide abuse controls. These limits protect one API process.
They never grant permission or authorize spending.
"""

from collections import OrderedDict
from ipaddress import IPv6Address, ip_address
from threading import Lock
from time import monotonic

from pydantic import Field, model_validator

from podgen.domain.errors import ContractError

from ..input_types import Input


class TrafficLimits(Input):
    concurrent_requests: int = Field(default=12, strict=True, ge=2, le=64)
    concurrent_media: int = Field(default=4, strict=True, ge=1, le=63)
    requests_per_second: int = Field(default=20, strict=True, ge=1, le=1000)
    logins_per_minute: int = Field(default=12, strict=True, ge=1, le=500)
    mutations_per_minute: int = Field(default=60, strict=True, ge=1, le=1000)

    @model_validator(mode="after")
    def leave_capacity(self):
        if self.concurrent_media >= self.concurrent_requests:
            raise ValueError("Reserve capacity for progress and control requests.")
        return self


class Bucket:
    """A bounded, process-local token bucket per caller, with LRU eviction."""

    def __init__(self, capacity, interval, *, keys=8192):
        self.capacity, self.rate = capacity, capacity / interval
        self.keys = keys
        self._entries = OrderedDict()
        self._lock = Lock()

    def consume(self, key):
        with self._lock:
            now = monotonic()
            left, then = self._entries.pop(key, (self.capacity, now))
            available = min(self.capacity, left + (now - then) * self.rate)
            allowed = available >= 1
            if len(self._entries) == self.keys:
                self._entries.popitem(last=False)
            self._entries[key] = (available - int(allowed), now)
            return allowed


def _network(scope):
    # Only the ASGI server resolves forwarding headers from explicitly trusted peers.
    peer = scope.get("client")
    if not peer:
        return None
    try:
        address = ip_address(peer[0])
    except ValueError:
        return None
    if isinstance(address, IPv6Address):
        return address.ipv4_mapped or address.packed[:8]
    return address


class Traffic:
    def __init__(self, limits):
        self.limits = limits
        self.clients = Bucket(2 * limits.requests_per_second, 2)
        self.logins = Bucket(limits.logins_per_minute, 60)
        self.mutations = Bucket(limits.mutations_per_minute, 60)
        self.active = self.media = 0
        self._lock = Lock()

    def check_account(self, account_id, method):
        if method not in ("GET", "HEAD", "OPTIONS") and not self.mutations.consume(account_id):
            raise ContractError("request_rate_limited")

    def enter(self, scope, *, media):
        peer = _network(scope)
        if not self.clients.consume(peer):
            return "request_rate_limited", 429
        if scope["path"] == "/api/auth/login" and not self.logins.consume(peer):
            return "login_rate_limited", 429
        with self._lock:
            if self.active >= self.limits.concurrent_requests or (
                media and self.media >= self.limits.concurrent_media
            ):
                return "server_at_capacity", 503
            self.active += 1
            self.media += int(media)
        return None

    def leave(self, *, media):
        with self._lock:
            self.active -= 1
            self.media -= int(media)
