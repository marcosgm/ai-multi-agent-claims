from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import claims_demo.policy_tool as policy_tool_module
from claims_demo.models import Claim
from claims_demo.policy_tool import PolicyLookupTool, format_policy_context


def test_policy_lookup_delegates_to_store_and_emits_tool_span(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[float, int]] = []
    expected = [
        {
            "policy_code": "HOME-CORE",
            "coverage_limit_gbp": 15_000.0,
            "deductible_gbp": 300.0,
            "coverage_type": "home",
            "description": "must not enter agent context",
        }
    ]

    class Store:
        def get_policy_matches(self, estimate_gbp: float, limit: int = 3) -> list[dict[str, Any]]:
            calls.append((estimate_gbp, limit))
            return expected

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(policy_tool_module, "_TRACER", provider.get_tracer("claims_demo.test"))
    claim = Claim("claim-policy-001", 900, "Synthetic", 0, 0)

    records = PolicyLookupTool(Store()).lookup(claim, agent_name="settlement_agent")

    assert records == expected
    assert calls == [(900, 3)]
    span = exporter.get_finished_spans()[0]
    assert span.name == "tool.policy_lookup"
    assert dict(span.attributes or {}) == {
        "claim.id": "claim-policy-001",
        "agent.name": "settlement_agent",
        "tool.name": "policy_lookup",
        "tool.match_count": 1,
    }


def test_policy_context_excludes_free_text_descriptions() -> None:
    context = format_policy_context(
        [
            {
                "policy_code": "HOME-CORE",
                "coverage_limit_gbp": 15_000.0,
                "deductible_gbp": 300.0,
                "coverage_type": "home",
                "description": "private free text",
            }
        ]
    )

    assert context == "HOME-CORE: limit GBP 15000.00, deductible GBP 300.00, type home"
    assert "private free text" not in context