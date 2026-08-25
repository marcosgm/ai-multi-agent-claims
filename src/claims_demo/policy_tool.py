from __future__ import annotations

from typing import Any, Protocol

from opentelemetry import trace

from claims_demo.models import Claim

_TRACER = trace.get_tracer("claims_demo")


class PolicyStore(Protocol):
    def get_policy_matches(self, estimate_gbp: float, limit: int = 3) -> list[dict[str, Any]]: ...


class PolicyLookup(Protocol):
    def lookup(self, claim: Claim, *, agent_name: str) -> list[dict[str, Any]]: ...


class PolicyLookupTool:
    def __init__(self, store: PolicyStore) -> None:
        self._store = store

    def lookup(self, claim: Claim, *, agent_name: str) -> list[dict[str, Any]]:
        with _TRACER.start_as_current_span(
            "tool.policy_lookup",
            attributes={
                "claim.id": claim.claim_id,
                "agent.name": agent_name,
                "tool.name": "policy_lookup",
            },
        ) as span:
            records = self._store.get_policy_matches(claim.estimate_gbp)
            span.set_attribute("tool.match_count", len(records))
            return records


def format_policy_context(records: list[dict[str, Any]]) -> str:
    if not records:
        return "No matching policies."
    return "; ".join(
        (
            f"{record['policy_code']}: limit GBP {float(record['coverage_limit_gbp']):.2f}, "
            f"deductible GBP {float(record['deductible_gbp']):.2f}, type {record['coverage_type']}"
        )
        for record in records
    )