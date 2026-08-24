from typing import Protocol

from claims_demo.models import Claim, DecisionRoute, TriageDecision, determine_settlement_route
from claims_demo.telemetry import triage_span


class AgentRuntime(Protocol):
    def fraud_score(self, claim: Claim) -> float:
        """Return a normalized synthetic fraud score."""


class SyntheticAgentRuntime:
    """Deterministic synthetic runtime used by local tests and demonstrations."""

    def fraud_score(self, claim: Claim) -> float:
        signals = 0
        if claim.notified_after_days > 14:
            signals += 1
        if claim.prior_claims_12m >= 2:
            signals += 1
        return round(signals / 2, 2)


class TriageService:
    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime

    def triage(self, claim: Claim) -> TriageDecision:
        with triage_span(
            claim_id=claim.claim_id,
            agent_name="triage",
            agent_role="coordinator",
            route="evaluate",
        ):
            fraud_score = self._runtime.fraud_score(claim)
            if fraud_score >= 0.6:
                with triage_span(
                    claim_id=claim.claim_id,
                    agent_name="fraud_agent",
                    agent_role="specialist",
                    route=DecisionRoute.HUMAN_REVIEW,
                ):
                    return TriageDecision(
                        route=DecisionRoute.HUMAN_REVIEW,
                        agent_path=("triage", "fraud_agent"),
                        reason="Synthetic fraud score requires human review",
                        fraud_score=fraud_score,
                    )

            with triage_span(
                claim_id=claim.claim_id,
                agent_name="settlement_agent",
                agent_role="specialist",
                route=DecisionRoute.SETTLEMENT,
            ):
                route = determine_settlement_route(claim)
                return TriageDecision(
                    route=route,
                    agent_path=("triage", "settlement_agent"),
                    reason="Synthetic settlement route",
                    fraud_score=fraud_score,
                    settlement_band=_settlement_band(claim.estimate_gbp),
                )


def _settlement_band(estimate_gbp: float) -> str:
    if estimate_gbp <= 2_500:
        return "A"
    if estimate_gbp <= 15_000:
        return "B"
    return "C"
