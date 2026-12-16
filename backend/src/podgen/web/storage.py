"""Storage shared by API, workers and operators. Credentials belong to the SDK."""

import re
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from botocore.config import Config

from podgen.domain.errors import ContractError
from podgen.persistence.objects import FileObjectStore, S3ObjectStore


def _endpoint(url):
    if not isinstance(url, str) or re.search(r"[\s\\]", url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if not host or parts.port == 0 or parts.username is not None or parts.query or parts.fragment:
            return False
        if parts.scheme == "https":
            return True
        # Plain HTTP is reserved for an operator's local integration endpoint.
        return parts.scheme == "http" and (host == "localhost" or ip_address(host).is_loopback)
    except ValueError:
        return False


@dataclass(frozen=True)
class S3Storage:
    bucket: str
    region: str | None = None
    endpoint_url: str | None = None

    def __post_init__(self):
        if (
            not isinstance(self.bucket, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", self.bucket)
            or ".." in self.bucket
            or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", self.bucket)
        ):
            raise ContractError("invalid_s3_bucket")
        if self.region is not None and (
            not isinstance(self.region, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", self.region)
        ):
            raise ContractError("invalid_s3_region")
        if self.endpoint_url is not None and not _endpoint(self.endpoint_url):
            raise ContractError("invalid_s3_endpoint")


def parse_storage(value, *, hosted):
    if isinstance(value, dict) and "bucket" in value and value.keys() <= {"bucket", "region", "endpoint_url"}:
        return S3Storage(**value)
    if not hosted and isinstance(value, (str, Path)) and str(value).strip():
        return Path(value).resolve()
    raise ContractError("invalid_web_object_storage")


def open_store(objects):
    if isinstance(objects, Path):
        return FileObjectStore(objects)
    if not isinstance(objects, S3Storage):
        raise ContractError("invalid_web_object_storage")
    client = boto3.session.Session().client(
        "s3",
        region_name=objects.region,
        endpoint_url=objects.endpoint_url,
        config=Config(
            connect_timeout=5, read_timeout=30, retries={"mode": "standard", "total_max_attempts": 3}
        ),
    )
    return S3ObjectStore(client, objects.bucket)
