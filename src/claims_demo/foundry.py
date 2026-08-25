import os
from dataclasses import dataclass
from typing import Any

from agent_framework.foundry import FoundryChatClient
from azure.identity import DefaultAzureCredential

from claims_demo.models import Claim, DecisionRoute, TriageDecision, determine_settlement_route
from claims_demo.policy_tool import PolicyLookup, format_policy_context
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
                "This is a deterministic routing task for synthetic claims only. "
                "Apply these rules in order and output exactly one line: \n"
                "1. If estimate_gbp > 15000, output ROUTE: fraud_agent. \n"
                "2. Else if notified_after_days > 14, output ROUTE: fraud_agent. \n"
                "3. Else if prior_claims_12m >= 2, output ROUTE: fraud_agent. \n"
                "4. Else if estimate_gbp >= 5000 and prior_claims_12m >= 1, output ROUTE: fraud_agent. \n"
                "5. Otherwise output ROUTE: settlement_agent. \n"
                "Do not approve payment. Do not add commentary or markdown."
            ),
        ),
        "fraud_agent": specialist_client.as_agent(
            name="fraud_agent",
            instructions=(
                "Assess only the synthetic claim fields. Require human review when any of these flags are present: "
                "estimate_gbp > 15000, notified_after_days > 14, prior_claims_12m >= 2, or "
                "(estimate_gbp >= 5000 and prior_claims_12m >= 1). Also treat luxury, jewelry, drug use, "
                "criminal history, or repeated short-window claims as elevated fraud risk. If any flag is present, "
                "return a human review recommendation. If no fraud indicators appear, mark the claim as low risk. "
                "Do not request or process real customer data."
            ),
        ),
        "settlement_agent": specialist_client.as_agent(
            name="settlement_agent",
            instructions=(
                "Classify the synthetic claim into a settlement band using only estimate_gbp. "
                "If estimate_gbp <= 2500, assign band A. If estimate_gbp <= 15000, assign band B. "
                "If estimate_gbp > 15000, trigger human review rather than settlement because the policy threshold is exceeded. "
                "Never approve payment. Return the band and the justification in plain language."
            ),
        ),
    }


class FoundryTriageService:
    def __init__(self, agents: dict[str, Any], policy_lookup: PolicyLookup) -> None:
        self._agents = agents
        self._policy_lookup = policy_lookup

    @classmethod
    def from_environment(cls, policy_lookup: PolicyLookup) -> "FoundryTriageService":
        return cls(build_foundry_agents(FoundrySettings.from_environment()), policy_lookup)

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
                policies = self._policy_lookup.lookup(claim, agent_name="fraud_agent")
                await self._agents["fraud_agent"].run(_specialist_message(message, policies))
            return TriageDecision(
                route=DecisionRoute.HUMAN_REVIEW,
                agent_path=("triage", "fraud_agent"),
                reason="Foundry coordinator routed to fraud review after policy context evaluation",
            )

        with triage_span(
            claim_id=claim.claim_id,
            agent_name="settlement_agent",
            agent_role="specialist",
            route=DecisionRoute.SETTLEMENT,
        ):
            policies = self._policy_lookup.lookup(claim, agent_name="settlement_agent")
            await self._agents["settlement_agent"].run(_specialist_message(message, policies))
        route = determine_settlement_route(claim)
        return TriageDecision(
            route=route,
            agent_path=("triage", "settlement_agent"),
            reason="Foundry coordinator routed to settlement after policy context evaluation",
        )


def _claim_message(claim: Claim) -> str:
    return (
        "Synthetic claim only. "
        f"Estimate GBP: {claim.estimate_gbp}; notified after days: {claim.notified_after_days}; "
        f"prior claims: {claim.prior_claims_12m}."
    )


def _specialist_message(message: str, policies: list[dict[str, Any]]) -> str:
    return f"{message}\nPolicy context: {format_policy_context(policies)}"


def _route_target(response_text: str) -> str:
    normalized = response_text.strip().lower()
    if "route: fraud_agent" in normalized or "fraud_agent" in normalized:
        return "fraud_agent"
    if "route: settlement_agent" in normalized or "settlement_agent" in normalized:
        return "settlement_agent"
    raise RuntimeError("Foundry coordinator returned an invalid route")
