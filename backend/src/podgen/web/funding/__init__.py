"""Customer pricing and funding gates for the hosted API and queue."""

from . import admission, control, execution, ledger
from .policy import Balance, FundingDenied, FundingPolicy, Quote
from .purchases import episode_purchase, has_episode, preview_purchase, validate_offer

__all__ = (
    "Funding",
    "FundingPolicy",
    "FundingDenied",
    "Quote",
    "Balance",
    "episode_purchase",
    "has_episode",
    "preview_purchase",
    "validate_offer",
)


class Funding:
    def __init__(self, policy: FundingPolicy | None):
        self.policy = policy

    @property
    def enabled(self):
        return self.policy is not None

    def quote(self, tx, purchase):
        control.require_enabled(tx, lock=False)
        return admission.prepare(tx, self.policy, purchase)[0]

    def reserve(self, tx, purchase, quote_hash):
        control.require_enabled(tx, lock=True)
        return admission.reserve(tx, self.policy, purchase, quote_hash)

    def verify(self, tx, job, *, kind=None, identity=None):
        execution.verify(tx, self.policy, job, kind=kind, identity=identity)

    def close(self, tx, job, status, code=None, result=None):
        execution.close(tx, job, status, code, result, policy=self.policy)

    replay = staticmethod(admission.replay)
    has_episode = staticmethod(has_episode)
    balance = staticmethod(ledger.balance)
