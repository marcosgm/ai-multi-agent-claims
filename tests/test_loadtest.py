import pytest

from claims_demo.loadtest import (
    MAX_CONCURRENCY,
    MAX_REQUESTS,
    LoadTestConfig,
    synthetic_claim,
    validate_target,
)


def test_load_test_rejects_unallowlisted_url() -> None:
    with pytest.raises(ValueError, match="allowlisted"):
        validate_target("https://example.com/triage")


def test_load_test_accepts_explicitly_allowlisted_https_target() -> None:
    validate_target(
        "https://ca-claims-triage.example.azurecontainerapps.io/triage",
        allowed_hosts={"ca-claims-triage.example.azurecontainerapps.io"},
    )


def test_load_test_accepts_settlement_scenario_and_generates_low_risk_claim() -> None:
    config = LoadTestConfig(
        base_url="http://localhost:8000/triage",
        requests=5,
        concurrency=2,
        scenario="settlement",
    )
    claim = synthetic_claim("run-123", 0, config.scenario)

    assert config.scenario == "settlement"
    assert claim["prior_claims_12m"] == 0
    assert 0 <= claim["notified_after_days"] <= 7
    assert claim["estimate_gbp"] < 15_000


def test_load_test_mixed_scenario_includes_more_settlement_cases() -> None:
    mixed_sequence = [
        synthetic_claim("run-123", index, "mixed")
        for index in range(8)
    ]
    settlement_count = sum(1 for claim in mixed_sequence if claim["estimate_gbp"] < 15_000 and claim["prior_claims_12m"] == 0)

    assert settlement_count >= 5


@pytest.mark.parametrize(
    ("requests", "concurrency"),
    [
        (MAX_REQUESTS + 1, 1),
        (1, MAX_CONCURRENCY + 1),
    ],
)
def test_load_test_rejects_limits_above_safe_cap(requests: int, concurrency: int) -> None:
    with pytest.raises(ValueError):
        LoadTestConfig(
            base_url="http://localhost:8000/triage",
            requests=requests,
            concurrency=concurrency,
        )
