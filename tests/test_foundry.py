import asyncio

import pytest

from claims_demo.foundry import FoundrySettings, FoundryTriageService
from claims_demo.models import Claim, DecisionRoute


def test_foundry_settings_require_project_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FOUNDRY_PROJECT_ENDPOINT", raising=False)

    with pytest.raises(RuntimeError, match="FOUNDRY_PROJECT_ENDPOINT"):
        FoundrySettings.from_environment()


def test_foundry_settings_read_named_model_deployments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://demo.services.ai.azure.com/api/projects/demo")
    monkeypatch.setenv("FOUNDRY_COORDINATOR_MODEL", "gpt-4.1")
    monkeypatch.setenv("FOUNDRY_SPECIALIST_MODEL", "gpt-4.1-mini")

    settings = FoundrySettings.from_environment()

    assert settings.coordinator_model == "gpt-4.1"
    assert settings.specialist_model == "gpt-4.1-mini"


def test_foundry_runtime_invokes_fraud_specialist_after_coordinator_route() -> None:
    calls: list[str] = []

    class Response:
        text = "ROUTE: fraud_agent"

    class Agent:
        def __init__(self, name: str) -> None:
            self.name = name

        async def run(self, _: str) -> Response:
            calls.append(self.name)
            return Response()

    service = FoundryTriageService(
        {
            "triage": Agent("triage"),
            "fraud_agent": Agent("fraud_agent"),
            "settlement_agent": Agent("settlement_agent"),
        }
    )

    decision = asyncio.run(
        service.triage(Claim("demo-foundry-001", 3_000, "Synthetic only", 0, 0))
    )

    assert calls == ["triage", "fraud_agent"]
    assert decision.route is DecisionRoute.HUMAN_REVIEW


def test_foundry_runtime_invokes_settlement_specialist_after_low_risk_route() -> None:
    calls: list[str] = []

    class Response:
        text = "ROUTE: settlement_agent"

    class Agent:
        def __init__(self, name: str) -> None:
            self.name = name

        async def run(self, _: str) -> Response:
            calls.append(self.name)
            return Response()

    service = FoundryTriageService(
        {
            "triage": Agent("triage"),
            "fraud_agent": Agent("fraud_agent"),
            "settlement_agent": Agent("settlement_agent"),
        }
    )

    decision = asyncio.run(
        service.triage(Claim("demo-foundry-002", 900, "Low-risk family claim", 2, 0))
    )

    assert calls == ["triage", "settlement_agent"]
    assert decision.route is DecisionRoute.SETTLEMENT
