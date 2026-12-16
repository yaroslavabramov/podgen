"""Authenticated transport to fixed Exa endpoints. Callers own durable dispatch."""

import os
import re
from decimal import Decimal

from podgen.domain.errors import ContractError
from podgen.research.hosted.transport import HttpTransport

API = "https://api.exa.ai"
AGENT = API + "/agent/runs"
KEY = "EXA_API_KEY"


def valid_job_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value) is not None


def charge(value):
    cost = value.get("costDollars")
    total = cost.get("total") if isinstance(cost, dict) else None
    if type(total) not in (int, float):
        return None
    amount = Decimal(str(total))
    return amount if amount.is_finite() and amount >= 0 else None


class Client:
    def __init__(self, timeout=135):
        self.transport = HttpTransport(timeout, key_header="x-api-key")

    def submit(self, prepared, credential):
        return self.transport.request("POST", AGENT, {}, credential, prepared["body"])

    def get(self, prepared, job_id, credential):
        if not valid_job_id(job_id):
            raise ContractError("invalid_exa_agent_id")
        return self.transport.request("GET", AGENT + "/" + job_id, {}, credential)

    def contents(self, body):
        return self.transport.request("POST", API + "/contents", {}, os.environ[KEY], body)
