"""Read process credentials from one explicit environment value or one mounted secret."""

import os
from pathlib import Path

from podgen.domain.errors import ContractError


def runtime_value(name):
    path = os.environ.get(name + "_FILE")
    direct = os.environ.get(name)
    if path and direct:
        raise ContractError("conflicting_runtime_secret", name)
    secret = Path(path).read_text().rstrip("\r\n") if path else direct
    if not secret:
        raise ContractError("missing_runtime_secret", name)
    return secret
