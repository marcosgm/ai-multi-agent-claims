from claims_demo.telemetry import behavior_attributes


def test_behavior_attributes_exclude_claim_description() -> None:
    attributes = behavior_attributes(
        claim_id="demo-001",
        agent_name="fraud_agent",
        agent_role="specialist",
        route="fraud_review",
        claim_description="This must not be exported",
        prompt="This must not be exported",
    )

    assert attributes == {
        "agent.name": "fraud_agent",
        "agent.role": "specialist",
        "claim.id": "demo-001",
        "decision.route": "fraud_review",
    }
