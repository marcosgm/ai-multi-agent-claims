from claims_demo.agents import SyntheticAgentRuntime, TriageService
from claims_demo.models import Claim, DecisionRoute


def test_late_frequent_claim_routes_to_fraud_then_human_review() -> None:
    claim = Claim(
        claim_id="demo-002",
        estimate_gbp=3_000,
        description="Synthetic test claim",
        notified_after_days=15,
        prior_claims_12m=2,
    )

    decision = TriageService(SyntheticAgentRuntime()).triage(claim)

    assert decision.route is DecisionRoute.HUMAN_REVIEW
    assert decision.agent_path == ("triage", "fraud_agent")


def test_low_risk_claim_routes_to_settlement() -> None:
    claim = Claim(
        claim_id="demo-003",
        estimate_gbp=2_500,
        description="Synthetic test claim",
        notified_after_days=0,
        prior_claims_12m=0,
    )

    decision = TriageService(SyntheticAgentRuntime()).triage(claim)

    assert decision.route is DecisionRoute.SETTLEMENT
    assert decision.agent_path == ("triage", "settlement_agent")
