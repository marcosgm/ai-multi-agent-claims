import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

from azure.monitor.opentelemetry import configure_azure_monitor
from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

logger = logging.getLogger(__name__)

_TRACER = trace.get_tracer("claims_demo")

_DATABASE_SPAN_ACTIONS = {
    "SELECT": "query",
    "MERGE": "write",
    "INSERT": "write",
    "HEALTH": "health",
}


def behavior_attributes(
    *,
    claim_id: str,
    agent_name: str,
    agent_role: str,
    route: str,
    **_: object,
) -> dict[str, str]:
    """Return the complete allowlist of agent-behavior telemetry attributes."""
    return {
        "agent.name": agent_name,
        "agent.role": agent_role,
        "claim.id": claim_id,
        "decision.route": route,
    }


def configure_telemetry() -> None:
    connection_string = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not connection_string:
        raise RuntimeError("APPLICATIONINSIGHTS_CONNECTION_STRING must be configured")

    try:
        configure_azure_monitor(
            connection_string=connection_string,
            logger_name="claims_demo",
            disable_offline_storage=True,
        )
    except ValueError:
        logger.warning(
            "APPLICATIONINSIGHTS_CONNECTION_STRING is set but not a valid Azure Monitor connection string; "
            "skipping Azure Monitor initialization.",
            exc_info=True,
        )


@contextmanager
def database_span(
    operation: str,
    collection: str,
    *,
    claim_id: str | None = None,
) -> Iterator[Span]:
    normalized_operation = operation.upper()
    action = _DATABASE_SPAN_ACTIONS[normalized_operation]
    attributes: dict[str, str | int] = {
        "db.system.name": "microsoft.sql_server",
        "db.namespace": "claims_demo",
        "db.operation.name": normalized_operation,
        "db.collection.name": collection,
        "server.port": 1433,
    }
    if claim_id is not None:
        attributes["claim.id"] = claim_id

    with _TRACER.start_as_current_span(
        f"db.{action} {collection}",
        attributes=attributes,
        kind=SpanKind.CLIENT,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))
            raise


@contextmanager
def triage_span(
    *,
    claim_id: str,
    agent_name: str,
    agent_role: str,
    route: str,
) -> Iterator[Span]:
    attributes = behavior_attributes(
        claim_id=claim_id,
        agent_name=agent_name,
        agent_role=agent_role,
        route=route,
    )
    with _TRACER.start_as_current_span(f"agent.{agent_name}", attributes=attributes) as span:
        yield span
