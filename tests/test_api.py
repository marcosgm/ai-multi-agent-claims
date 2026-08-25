import pytest
from fastapi.testclient import TestClient

from claims_demo import api
from claims_demo.api import app
from claims_demo.models import DecisionRoute, TriageDecision


def test_health_endpoint_reports_service_status() -> None:
    response = TestClient(app).get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": {"kind": "memory", "status": "ready"},
    }
    assert "server" not in response.text.lower()
    assert "client_id" not in response.text.lower()


def test_triage_endpoint_returns_human_review_for_risky_claim() -> None:
    response = TestClient(app).post(
        "/triage",
        json={
            "claim_id": "demo-api-001",
            "estimate_gbp": 3_000,
            "description": "Synthetic test claim",
            "notified_after_days": 15,
            "prior_claims_12m": 2,
        },
    )

    assert response.status_code == 200
    assert response.json()["route"] == "human_review"
    assert response.json()["agent_path"] == ["triage", "fraud_agent"]


def test_application_selects_foundry_runtime_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    policy_lookup = object()
    monkeypatch.setenv("AGENT_RUNTIME", "foundry")
    monkeypatch.setattr(api.FoundryTriageService, "from_environment", lambda lookup: sentinel if lookup is policy_lookup else None)

    assert api.create_triage_service(policy_lookup) is sentinel


def test_application_defaults_to_foundry_runtime_when_project_endpoint_is_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    policy_lookup = object()
    monkeypatch.delenv("AGENT_RUNTIME", raising=False)
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://demo.services.ai.azure.com/api/projects/demo")
    monkeypatch.setattr(api.FoundryTriageService, "from_environment", lambda lookup: sentinel if lookup is policy_lookup else None)

    assert api.create_triage_service(policy_lookup) is sentinel


def test_application_rejects_unknown_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RUNTIME", "unknown")

    with pytest.raises(RuntimeError, match="AGENT_RUNTIME"):
        api.create_triage_service(object())


def test_application_initializes_telemetry_when_connection_string_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initialized = False

    def configure() -> None:
        nonlocal initialized
        initialized = True

    monkeypatch.setattr(api, "configure_telemetry", configure)
    monkeypatch.setenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "InstrumentationKey=synthetic")
    with TestClient(app):
        pass

    assert initialized


def test_application_instruments_fastapi_when_connection_string_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instrumented = False

    def fake_instrument_app(*args: object, **kwargs: object) -> None:
        nonlocal instrumented
        instrumented = True

    monkeypatch.setattr(api, "FastAPIInstrumentor", type("FastAPIInstrumentor", (), {"instrument_app": staticmethod(fake_instrument_app)}), raising=False)
    monkeypatch.setenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "InstrumentationKey=synthetic")
    with TestClient(app):
        pass

    assert instrumented


def test_human_review_endpoint_renders_queue_table() -> None:
    response = TestClient(app).get("/human-review")

    assert response.status_code == 200
    assert "<table" in response.text.lower()
    assert "claim_id" in response.text.lower()


def test_demo_ui_renders_form_and_scenario_controls() -> None:
    response = TestClient(app).get("/demo")

    assert response.status_code == 200
    assert "<form" in response.text.lower()
    assert "claim_id" in response.text.lower()
    assert "scenario" in response.text.lower()
    assert "submit" in response.text.lower()
    assert "applyScenario" in response.text
    assert "SCENARIO_LIBRARY" in response.text


def test_demo_ui_uses_low_risk_defaults() -> None:
    response = TestClient(app).get("/demo")

    assert response.status_code == 200
    assert 'value="demo-web-low_risk"' in response.text
    assert 'value="900"' in response.text
    assert "Low-risk family claim for a small repair." in response.text


def test_demo_post_awaits_async_foundry_triage_result() -> None:
    async def fake_triage(claim: object) -> object:
        return TriageDecision(
            route=DecisionRoute.HUMAN_REVIEW,
            agent_path=("triage", "fraud_agent"),
            reason="Foundry demo route",
            fraud_score=0.9,
        )

    monkeypatched = type("Service", (), {"triage": staticmethod(fake_triage)})
    original = api._triage_service
    api._triage_service = monkeypatched()
    try:
        response = TestClient(app).post(
            "/demo",
            data={
                "scenario": "fraud_review",
                "claim_id": "demo-web-async",
                "estimate_gbp": 4000,
                "description": "Async foundry demo claim",
                "notified_after_days": 10,
                "prior_claims_12m": 2,
            },
        )
        assert response.status_code == 200
        assert "Result" in response.text
        assert "human_review" in response.text.lower()
        assert 'value="demo-web-async"' in response.text
        assert "Async foundry demo claim" in response.text
        assert "triage, fraud_agent" in response.text
        assert "Foundry demo route" in response.text
    finally:
        api._triage_service = original
