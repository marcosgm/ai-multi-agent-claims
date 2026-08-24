import pytest

from claims_demo.loadtest import (
    MAX_CONCURRENCY,
    MAX_REQUESTS,
    LoadTestConfig,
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
