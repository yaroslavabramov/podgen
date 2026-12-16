"""One native HTTP exchange, from intent to the durable response."""

from dataclasses import dataclass

from .commission import now
from .projection import apply_receipt, intent_head
from .receipt import metadata


@dataclass(frozen=True)
class Exchange:
    key: str
    intent: dict
    pending: dict

    @classmethod
    def plan(cls, journal, previous, action):
        pending = intent_head(previous, action)
        intent = dict(
            operation=action,
            created_at=now(),
            manifest_ref=journal.ref("manifest").model_dump(mode="json"),
            approval_ref=journal.ref("approval").model_dump(mode="json"),
            provider_job_id=previous["current"]["id"] if previous["current"] else None,
        )
        return cls(f"exchange:{pending['exchanges']}", intent, pending)

    def execute(self, journal, provider, request, credential, *, price=None, observation=None):
        action = self.intent["operation"]
        if action == "submit":
            response = provider.submit(request, credential)
        else:
            response = getattr(provider, action)(request, self.intent["provider_job_id"], credential)
        receipt = metadata(journal, self.key, response)
        captured, decoded = apply_receipt(self.pending, self.key, receipt, response.body)
        fee = price(journal, self.key, request, decoded[1]) if price and decoded else None
        if observation is not None:
            from .observation import capture

            capture(journal, observation, self, receipt, captured, response.body, fee)
        else:
            journal.exchange(self.key + ":receipt", receipt, self.pending, captured, response.body, fee)
        error = None
        if (
            not response.complete
            or response.error
            or response.status_code is None
            or response.status_code >= 300
        ):
            error = response.error or f"http_{response.status_code}"
        return captured, decoded, error
