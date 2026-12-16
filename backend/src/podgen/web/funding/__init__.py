"""Customer pricing and funding gates for the hosted API and queue."""

from . import admission, execution, ledger
from .policy import Balance, FundingDenied, FundingPolicy, Quote
from .purchases import episode_purchase, preview_purchase

__all__ = (
    "Funding",
    "FundingPolicy",
    "FundingDenied",
    "Quote",
    "Balance",
    "episode_purchase",
    "preview_purchase",
)


class Funding:
    def __init__(self, policy: FundingPolicy | None):
        self.policy = policy

    @property
    def enabled(self):
        return self.policy is not None

    def quote(self, tx, purchase):
        return admission.prepare(tx, self.policy, purchase)[0]

    def reserve(self, tx, purchase, quote_hash):
        return admission.reserve(tx, self.policy, purchase, quote_hash)

    def verify(self, tx, job, *, kind=None, identity=None):
        execution.verify(tx, self.policy, job, kind=kind, identity=identity)

    replay = staticmethod(admission.replay)
    balance = staticmethod(ledger.balance)
    close = staticmethod(execution.close)
