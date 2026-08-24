import pytest

from claims_demo.models import Claim, DecisionRoute, determine_settlement_route


@pytest.mark.parametrize(
    ("estimate_gbp", "expected_route"),
    [
        (2_500, DecisionRoute.SETTLEMENT),
        (15_000, DecisionRoute.SETTLEMENT),
        (15_001, DecisionRoute.HUMAN_REVIEW),
    ],
)
def test_settlement_route_respects_human_review_threshold(
    estimate_gbp: float, expected_route: DecisionRoute
) -> None:
    claim = Claim(
        claim_id="demo-001",
        estimate_gbp=estimate_gbp,
        description="Synthetic test claim",
        notified_after_days=0,
        prior_claims_12m=0,
    )

    assert determine_settlement_route(claim) is expected_route


def test_claim_rejects_empty_identifier() -> None:
    with pytest.raises(ValueError, match="claim_id"):
        Claim(
            claim_id="",
            estimate_gbp=100,
            description="Synthetic test claim",
            notified_after_days=0,
            prior_claims_12m=0,
        )
