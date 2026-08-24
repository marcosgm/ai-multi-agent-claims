from dataclasses import dataclass
from enum import StrEnum


class DecisionRoute(StrEnum):
    SETTLEMENT = "settlement"
    FRAUD_REVIEW = "fraud_review"
    HUMAN_REVIEW = "human_review"


@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: str
    estimate_gbp: float
    description: str
    notified_after_days: int
    prior_claims_12m: int

    def __post_init__(self) -> None:
        if not self.claim_id.strip():
            raise ValueError("claim_id must not be empty")
        if self.estimate_gbp < 0:
            raise ValueError("estimate_gbp must not be negative")
        if self.notified_after_days < 0:
            raise ValueError("notified_after_days must not be negative")
        if self.prior_claims_12m < 0:
            raise ValueError("prior_claims_12m must not be negative")


@dataclass(frozen=True, slots=True)
class TriageDecision:
    route: DecisionRoute
    agent_path: tuple[str, ...]
    reason: str
    fraud_score: float | None = None
    settlement_band: str | None = None


def determine_settlement_route(claim: Claim) -> DecisionRoute:
    if claim.estimate_gbp > 15_000:
        return DecisionRoute.HUMAN_REVIEW
    return DecisionRoute.SETTLEMENT
