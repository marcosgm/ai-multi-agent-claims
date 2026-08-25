import struct
import sys
from types import SimpleNamespace

import pytest

from claims_demo.store import ClaimStore, InMemoryClaimStore, render_review_queue
from claims_demo.models import Claim, DecisionRoute, TriageDecision


def test_in_memory_policy_lookup_uses_estimate_limit() -> None:
    store = InMemoryClaimStore()

    matches = store.get_policy_matches(12_000)

    assert len(matches) >= 2
    assert matches[0]["policy_code"] in {"AUTO-PREMIUM", "HOME-PLUS"}


def test_in_memory_review_queue_renders_rows() -> None:
    store = InMemoryClaimStore()
    claim = Claim(
        claim_id="queue-demo-001",
        estimate_gbp=18_000,
        description="Synthetic high-value claim",
        notified_after_days=10,
        prior_claims_12m=1,
    )
    decision = TriageDecision(
        route=DecisionRoute.HUMAN_REVIEW,
        agent_path=("triage", "fraud_agent"),
        reason="Synthetic fraud score requires human review",
        fraud_score=0.8,
    )

    store.record_claim_result(claim, decision)
    queue = store.list_human_review_queue()

    assert queue[0]["claim_id"] == "queue-demo-001"
    assert "<table" in render_review_queue(queue).lower()


def test_claim_store_can_cache_a_human_review_queue() -> None:
    store = ClaimStore(sql_server=None, sql_database=None)
    store.initialize()

    assert isinstance(store.list_human_review_queue(), list)
    assert store.backend_status() == {"kind": "memory", "status": "ready"}


def test_claim_store_requires_complete_sql_configuration() -> None:
    with pytest.raises(ValueError, match="AZURE_SQL_SERVER and AZURE_SQL_DATABASE"):
        ClaimStore(sql_server="claims-demo.database.windows.net", sql_database=None)


def test_claim_store_uses_managed_identity_token_for_sql_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection_calls: list[tuple[str, dict[int, bytes]]] = []

    class Credential:
        def get_token(self, scope: str) -> SimpleNamespace:
            assert scope == "https://database.windows.net/.default"
            return SimpleNamespace(token="demo-token")

    def connect(connection_string: str, *, attrs_before: dict[int, bytes]) -> object:
        connection_calls.append((connection_string, attrs_before))
        return object()

    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect))
    store = ClaimStore(
        sql_server="claims-demo.database.windows.net",
        sql_database="claims_demo",
        client_id="identity-client-id",
        credential=Credential(),
    )

    store._connect()

    token_bytes = "demo-token".encode("utf-16-le")
    assert connection_calls == [
        (
            "Driver={ODBC Driver 18 for SQL Server};"
            "Server=tcp:claims-demo.database.windows.net,1433;"
            "Database=claims_demo;Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30",
            {1256: struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)},
        )
    ]


def test_configured_sql_initialization_verifies_schema_without_creating_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statements: list[str] = []

    class Cursor:
        def __enter__(self) -> "Cursor":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, statement: str) -> None:
            statements.append(statement)

        def fetchone(self) -> tuple[int, int, int]:
            return (1, 1, 1)

    class Connection:
        def __enter__(self) -> "Connection":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def cursor(self) -> Cursor:
            return Cursor()

    store = ClaimStore("server.database.windows.net", "claims_demo", credential=object())
    monkeypatch.setattr(store, "_connect", lambda: Connection())

    store.initialize()

    sql = "\n".join(statements).upper()
    assert "OBJECT_ID" in sql
    assert "INSURANCE_POLICIES" in sql
    assert "HUMAN_REVIEW_QUEUE" in sql
    assert "CREATE TABLE" not in sql
    assert store.backend_status() == {"kind": "sqlserver", "status": "connected"}


def test_configured_sql_failure_propagates_without_memory_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ClaimStore("server.database.windows.net", "claims_demo", credential=object())

    def fail_connection() -> object:
        raise RuntimeError("sql unavailable")

    monkeypatch.setattr(store, "_connect", fail_connection)

    with pytest.raises(RuntimeError, match="sql unavailable"):
        store.initialize()

    assert store.database_kind == "sqlserver"
