from claims_demo.agents import SyntheticAgentRuntime, TriageService
from claims_demo.models import Claim, DecisionRoute


class RecordingPolicyLookup:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def lookup(self, claim: Claim, *, agent_name: str) -> list[dict[str, object]]:
        self.calls.append((claim.claim_id, agent_name))
        return []


def triage_service(policy_lookup: RecordingPolicyLookup | None = None) -> TriageService:
    return TriageService(SyntheticAgentRuntime(), policy_lookup or RecordingPolicyLookup())


def test_late_frequent_claim_routes_to_fraud_then_human_review() -> None:
    claim = Claim(
        claim_id="demo-002",
        estimate_gbp=3_000,
        description="Synthetic test claim",
        notified_after_days=15,
        prior_claims_12m=2,
    )

    policy_lookup = RecordingPolicyLookup()
    decision = triage_service(policy_lookup).triage(claim)

    assert decision.route is DecisionRoute.HUMAN_REVIEW
    assert decision.agent_path == ("triage", "fraud_agent")
    assert policy_lookup.calls == [("demo-002", "fraud_agent")]


def test_low_risk_claim_routes_to_settlement() -> None:
    claim = Claim(
        claim_id="demo-003",
        estimate_gbp=2_500,
        description="Synthetic test claim",
        notified_after_days=0,
        prior_claims_12m=0,
    )

    policy_lookup = RecordingPolicyLookup()
    decision = triage_service(policy_lookup).triage(claim)

    assert decision.route is DecisionRoute.SETTLEMENT
    assert decision.agent_path == ("triage", "settlement_agent")
    assert policy_lookup.calls == [("demo-003", "settlement_agent")]


def test_luxury_and_frequent_claims_increase_risk() -> None:
    claim = Claim(
        claim_id="demo-004",
        estimate_gbp=20_000,
        description="Luxury watch claim; customer has made many recent claims in the last month.",
        notified_after_days=10,
        prior_claims_12m=5,
    )

    decision = triage_service().triage(claim)

    assert decision.route is DecisionRoute.HUMAN_REVIEW
    assert decision.agent_path == ("triage", "fraud_agent")


def test_trustworthy_older_customer_and_kids_claims_reduce_risk() -> None:
    claim = Claim(
        claim_id="demo-005",
        estimate_gbp=900,
        description="Long-standing retired customer, toy repair for the child; genuinely trustworthy claimant.",
        notified_after_days=2,
        prior_claims_12m=0,
    )

    decision = triage_service().triage(claim)

    assert decision.route is DecisionRoute.SETTLEMENT
    assert decision.agent_path == ("triage", "settlement_agent")


def test_drug_use_or_prior_crime_increases_risk() -> None:
    claim = Claim(
        claim_id="demo-006",
        estimate_gbp=4_000,
        description="Customer has prior drug offense and criminal history; claim is for medical emergency.",
        notified_after_days=8,
        prior_claims_12m=1,
    )

    decision = triage_service().triage(claim)

    assert decision.route is DecisionRoute.HUMAN_REVIEW
    assert decision.agent_path == ("triage", "fraud_agent")
