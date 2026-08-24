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
    store = ClaimStore(database_url=None)
    store.initialize()

    assert isinstance(store.list_human_review_queue(), list)


def test_claim_store_recognizes_sql_server_urls() -> None:
    store = ClaimStore(
        database_url=(
            "mssql+pyodbc://claimsadmin:Password123!@claims-demo.database.windows.net:1433/"
            "claims_demo?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no"
        )
    )

    assert store.database_kind == "sqlserver"
