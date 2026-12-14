"""One local receipt per request. No keys or local project identifiers in receipts."""

import fcntl
import gzip
import hashlib
import json
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "tmp" / HERE.name
OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
ORIGINS = {
    "voyage": "https://api.voyageai.com/v1",
    "openai": "https://api.openai.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta",
}


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()


def load(path):
    return json.loads(path.read_bytes())


def key(value):
    return hashlib.sha256(value).hexdigest()


def client(provider, live=False):
    if not live:
        return nullcontext(SimpleNamespace(base_url=ORIGINS[provider] + "/"))
    token = dotenv_values(ROOT / ".env")[
        ("JEMINI" if provider == "google" else provider.upper()) + "_API_KEY"
    ]
    headers = (
        {"x-goog-api-key": token}
        if provider == "google"
        else {"Authorization": "Bearer " + token}
    )
    return httpx.Client(base_url=ORIGINS[provider], timeout=120, headers=headers)


class Rejected(Exception):
    pass


def call(conn, route, body, bucket, *, live=False, file=None):
    raw = encode(body)
    signature = key(encode([str(conn.base_url), route, key(raw)]))
    directory = OUT / bucket / signature
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "response.gz"
    pending = directory / "pending"
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if archive.exists():
            return json.loads(gzip.decompress(archive.read_bytes()))
        if pending.exists():
            raise RuntimeError("Check uncertain outcome " + signature)
        if not live:
            raise FileNotFoundError(bucket + " " + signature)
        for attempt in range(4):
            pending.write_bytes(encode({"time": time.time(), "hash": signature}))
            start = time.monotonic()
            kwargs = (
                {"content": raw, "headers": {"Content-Type": "application/json"}}
                if file is None
                else {"data": {"purpose": body["purpose"]}, "files": {"file": file}}
            )
            response = conn.post(route, **kwargs)
            elapsed = time.monotonic() - start
            payload = response.content
            record = {
                "status": response.status_code,
                "seconds": round(elapsed, 3),
                "input_bytes": int(response.request.headers["content-length"]),
                "output_bytes": len(payload),
                "time": time.time(),
                "request_id": response.headers.get("x-request-id"),
                "sha": key(payload),
            }
            stamp = str(time.time_ns())
            record["limits"] = {
                k: v
                for k, v in response.headers.items()
                if "ratelimit" in k or "retry-after" in k
            }
            (directory / (stamp + ".json")).write_bytes(encode(record))
            if response.is_success:
                temp = directory / "complete.tmp"
                temp.write_bytes(gzip.compress(payload, compresslevel=1))
                temp.rename(archive)
                pending.unlink()
                return response.json()
            (directory / (stamp + ".error")).write_bytes(payload)
            if 400 <= response.status_code < 500 and response.status_code != 408:
                pending.unlink()
            detail = payload.decode(errors="replace")[:320]
            if (
                response.status_code == 429
                and attempt < 3
                and "insufficient_quota" not in detail
            ):
                delay = float(
                    response.headers.get("retry-after") or (10 * (attempt + 1))
                )
                print(bucket, 429, delay, flush=True)
                time.sleep(min(65, delay))
                continue
            raise Rejected((bucket, response.status_code, signature))
