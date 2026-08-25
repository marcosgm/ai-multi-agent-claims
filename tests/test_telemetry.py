import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

import claims_demo.telemetry as telemetry
from claims_demo.telemetry import behavior_attributes, database_span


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


@pytest.fixture
def span_exporter(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry, "_TRACER", provider.get_tracer("claims_demo.test"))
    return exporter


def test_database_span_emits_stable_sql_dependency_attributes(
    span_exporter: InMemorySpanExporter,
) -> None:
    with database_span("SELECT", "insurance_policies", claim_id="claim-001"):
        pass

    span = span_exporter.get_finished_spans()[0]
    assert span.name == "db.query insurance_policies"
    assert span.kind is SpanKind.CLIENT
    assert dict(span.attributes or {}) == {
        "db.system.name": "microsoft.sql_server",
        "db.namespace": "claims_demo",
        "db.operation.name": "SELECT",
        "db.collection.name": "insurance_policies",
        "server.port": 1433,
        "claim.id": "claim-001",
    }


def test_database_span_records_and_reraises_failures(
    span_exporter: InMemorySpanExporter,
) -> None:
    with pytest.raises(RuntimeError, match="query failed"):
        with database_span("SELECT", "insurance_policies"):
            raise RuntimeError("query failed")

    span = span_exporter.get_finished_spans()[0]
    assert span.status.status_code is StatusCode.ERROR
    assert [event.name for event in span.events] == ["exception"]
