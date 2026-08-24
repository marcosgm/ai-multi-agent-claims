import os
from dataclasses import dataclass
from typing import Any

from agent_framework.foundry import FoundryChatClient
from azure.identity import DefaultAzureCredential

from claims_demo.models import Claim, DecisionRoute, TriageDecision, determine_settlement_route
from claims_demo.telemetry import triage_span

@dataclass(frozen=True, slots=True)
class FoundrySettings:
    project_endpoint: str
    coordinator_model: str
    specialist_model: str

    @classmethod
    def from_environment(cls) -> "FoundrySettings":
        project_endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
        if not project_endpoint:
            raise RuntimeError("FOUNDRY_PROJECT_ENDPOINT must be configured")
        return cls(
            project_endpoint=project_endpoint,
            coordinator_model=os.environ.get("FOUNDRY_COORDINATOR_MODEL", "gpt-4.1"),
            specialist_model=os.environ.get("FOUNDRY_SPECIALIST_MODEL", "gpt-4.1-mini"),
        )


def build_foundry_agents(settings: FoundrySettings) -> dict[str, Any]:
    """Create named Foundry-native agents using the deployment's managed identity."""
    credential = DefaultAzureCredential()
    coordinator_client = FoundryChatClient(
        project_endpoint=settings.project_endpoint,
        model=settings.coordinator_model,
        credential=credential,
    )
    specialist_client = FoundryChatClient(
        project_endpoint=settings.project_endpoint,
        model=settings.specialist_model,
        credential=credential,
    )
    return {
        "triage": coordinator_client.as_agent(
            name="triage",
            instructions=(
                "Route synthetic claims to fraud_agent when the risk indicators require review. "
                "Route otherwise to settlement_agent. Respond with exactly ROUTE: fraud_agent or "
                "ROUTE: settlement_agent. Do not approve a payment."
            ),
        ),
        "fraud_agent": specialist_client.as_agent(
            name="fraud_agent",
            instructions=(
                "Assess synthetic fraud indicators. Require human review for elevated risk. "
                "Do not process or request real customer data."
            ),
        ),
        "settlement_agent": specialist_client.as_agent(
            name="settlement_agent",
            instructions=(
                "Classify synthetic estimates into settlement bands. "
                "Require human review for estimates over 15000 GBP. Never approve payment."
            ),
        ),
    }


class FoundryTriageService:
    def __init__(self, agents: dict[str, Any]) -> None:
        self._agents = agents

    @classmethod
    def from_environment(cls) -> "FoundryTriageService":
        return cls(build_foundry_agents(FoundrySettings.from_environment()))

    async def triage(self, claim: Claim) -> TriageDecision:
        message = _claim_message(claim)
        with triage_span(
            claim_id=claim.claim_id,
            agent_name="triage",
            agent_role="coordinator",
            route="evaluate",
        ):
            response = await self._agents["triage"].run(message)

        target = _route_target(response.text)
        if target == "fraud_agent":
            with triage_span(
                claim_id=claim.claim_id,
                agent_name="fraud_agent",
                agent_role="specialist",
                route=DecisionRoute.HUMAN_REVIEW,
            ):
                await self._agents["fraud_agent"].run(message)
            return TriageDecision(
                route=DecisionRoute.HUMAN_REVIEW,
                agent_path=("triage", "fraud_agent"),
                reason="Foundry coordinator routed to fraud review",
            )

        with triage_span(
            claim_id=claim.claim_id,
            agent_name="settlement_agent",
            agent_role="specialist",
            route=DecisionRoute.SETTLEMENT,
        ):
            await self._agents["settlement_agent"].run(message)
        route = determine_settlement_route(claim)
        return TriageDecision(
            route=route,
            agent_path=("triage", "settlement_agent"),
            reason="Foundry coordinator routed to settlement",
        )


def _claim_message(claim: Claim) -> str:
    return (
        "Synthetic claim only. "
        f"Estimate GBP: {claim.estimate_gbp}; notified after days: {claim.notified_after_days}; "
        f"prior claims: {claim.prior_claims_12m}."
    )


def _route_target(response_text: str) -> str:
    normalized = response_text.strip().lower()
    if "route: fraud_agent" in normalized:
        return "fraud_agent"
    if "route: settlement_agent" in normalized:
        return "settlement_agent"
    raise RuntimeError("Foundry coordinator returned an invalid route")
