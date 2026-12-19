"""Correct the index between a reader's findings and judgments, never their content."""

from dataclasses import dataclass

from podgen.domain.errors import ContractError
from podgen.domain.role_output import RoleOutput

from .consistency import link_errors, validate
from .schemas import AuditedReader, FindingLink


class LinkChoices(RoleOutput):
    finding_links: list[FindingLink]


def _turns(row):
    return sorted({anchor.utterance_index for anchor in row.anchors})


@dataclass(frozen=True)
class LinkRepairPlan:
    feedback: AuditedReader
    errors: dict

    @classmethod
    def build(cls, feedback):
        if not isinstance(feedback, AuditedReader) or not feedback.findings:
            return None
        decisions = feedback.audit.judgments
        if len({d.decision_id for d in decisions}) != len(decisions):
            return None
        errors = link_errors(feedback.model_dump(mode="json"))
        return cls(feedback, errors) if errors else None

    def as_payload(self):
        return dict(
            errors=list(self.errors.values()),
            findings=[
                dict(
                    finding_index=i,
                    turns=_turns(f),
                    problem=f.observation,
                    requested_change=f.requested_change,
                )
                for i, f in enumerate(self.feedback.findings)
            ],
            judgments=[
                dict(decision_id=d.decision_id, turns=_turns(d), verdict=d.verdict, rationale=d.rationale)
                for d in self.feedback.audit.judgments
            ],
            rejected_links=[row.model_dump(mode="json") for row in self.feedback.finding_links],
        )

    def apply(self, choices: LinkChoices):
        for link in choices.finding_links:
            if len(link.decision_ids) != len(set(link.decision_ids)):
                raise ContractError("audit_duplicate_link_target")
        repaired = self.feedback.model_copy(update={"finding_links": choices.finding_links})
        validate(repaired.model_dump(mode="json"))
        return repaired
