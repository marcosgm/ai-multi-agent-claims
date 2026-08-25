from typing import Protocol

from claims_demo.models import Claim, DecisionRoute, TriageDecision, determine_settlement_route
from claims_demo.policy_tool import PolicyLookup
from claims_demo.telemetry import triage_span


class AgentRuntime(Protocol):
    def fraud_score(self, claim: Claim) -> float:
        """Return a normalized synthetic fraud score."""


class SyntheticAgentRuntime:
    """Deterministic synthetic runtime used by local tests and demonstrations."""

    def fraud_score(self, claim: Claim) -> float:
        description = claim.description.lower()
        signals = 0.0

        if claim.notified_after_days > 14:
            signals += 0.25
        if claim.prior_claims_12m >= 2:
            signals += 0.35
        if claim.prior_claims_12m >= 4:
            signals += 0.15
        if claim.estimate_gbp >= 15_000:
            signals += 0.35
        if claim.estimate_gbp >= 5_000 and claim.prior_claims_12m >= 1:
            signals += 0.15

        luxury_terms = ("luxury", "designer", "jewelry", "watch", "expensive", "high value", "premium")
        if any(term in description for term in luxury_terms):
            signals += 0.25

        trustworthy_terms = ("old person", "elderly", "retired", "trustworthy", "loyal", "reliable", "long-standing")
        if any(term in description for term in trustworthy_terms):
            signals -= 0.35

        crime_terms = (
            "drug user",
            "drug use",
            "drug offense",
            "drug offence",
            "criminal",
            "criminal history",
            "prior crime",
            "broken the law",
            "felony",
            "misdemeanor",
            "arrest",
            "conviction",
        )
        if any(term in description for term in crime_terms):
            signals += 0.7

        child_terms = ("kid", "kids", "child", "children", "toy", "toys", "playset")
        if any(term in description for term in child_terms):
            signals -= 0.25

        return round(max(0.0, min(1.0, signals)), 2)


class TriageService:
    def __init__(self, runtime: AgentRuntime, policy_lookup: PolicyLookup) -> None:
        self._runtime = runtime
        self._policy_lookup = policy_lookup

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
                    self._policy_lookup.lookup(claim, agent_name="fraud_agent")
                    return TriageDecision(
                        route=DecisionRoute.HUMAN_REVIEW,
                        agent_path=("triage", "fraud_agent"),
                        reason="Synthetic fraud score requires human review after policy context evaluation",
                        fraud_score=fraud_score,
                    )

            with triage_span(
                claim_id=claim.claim_id,
                agent_name="settlement_agent",
                agent_role="specialist",
                route=DecisionRoute.SETTLEMENT,
            ):
                self._policy_lookup.lookup(claim, agent_name="settlement_agent")
                route = determine_settlement_route(claim)
                return TriageDecision(
                    route=route,
                    agent_path=("triage", "settlement_agent"),
                    reason="Synthetic settlement route after policy context evaluation",
                    fraud_score=fraud_score,
                    settlement_band=_settlement_band(claim.estimate_gbp),
                )


def _settlement_band(estimate_gbp: float) -> str:
    if estimate_gbp <= 2_500:
        return "A"
    if estimate_gbp <= 15_000:
        return "B"
    return "C"
