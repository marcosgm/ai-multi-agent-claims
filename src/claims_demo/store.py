from __future__ import annotations

import html
import os
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from azure.identity import DefaultAzureCredential

from claims_demo.models import Claim, DecisionRoute, TriageDecision
from claims_demo.telemetry import database_span


@dataclass(frozen=True, slots=True)
class PolicyRecord:
    policy_code: str
    policy_name: str
    coverage_limit_gbp: float
    deductible_gbp: float
    description: str
    coverage_type: str


class InMemoryClaimStore:
    def __init__(self) -> None:
        self._policies: list[dict[str, Any]] = [
            {
                "policy_code": "AUTO-PLUS",
                "policy_name": "Auto Plus",
                "coverage_limit_gbp": 10_000,
                "deductible_gbp": 250,
                "description": "Vehicle damage and third-party cover for standard claims.",
                "coverage_type": "motor",
            },
            {
                "policy_code": "AUTO-PREMIUM",
                "policy_name": "Auto Premium",
                "coverage_limit_gbp": 25_000,
                "deductible_gbp": 500,
                "description": "Enhanced motor cover for high-value and multi-vehicle claims.",
                "coverage_type": "motor",
            },
            {
                "policy_code": "HOME-CORE",
                "policy_name": "Home Core",
                "coverage_limit_gbp": 15_000,
                "deductible_gbp": 300,
                "description": "Standard home insurance for moderate property and contents claims.",
                "coverage_type": "home",
            },
            {
                "policy_code": "HOME-PLUS",
                "policy_name": "Home Plus",
                "coverage_limit_gbp": 35_000,
                "deductible_gbp": 750,
                "description": "Comprehensive home cover for larger property claims and higher deductibles.",
                "coverage_type": "home",
            },
        ]
        self._claims: list[dict[str, Any]] = []
        self._queue: list[dict[str, Any]] = []

    def initialize(self) -> None:
        return None

    def get_policy_matches(self, estimate_gbp: float, limit: int = 3) -> list[dict[str, Any]]:
        matches = [
            record for record in self._policies if float(record["coverage_limit_gbp"]) >= float(estimate_gbp)
        ]
        return sorted(matches, key=lambda item: item["coverage_limit_gbp"], reverse=True)[:limit]

    def list_human_review_queue(self) -> list[dict[str, Any]]:
        return [row.copy() for row in self._queue]

    def record_claim_result(self, claim: Claim, decision: TriageDecision) -> None:
        self._claims.append(
            {
                "claim_id": claim.claim_id,
                "estimate_gbp": claim.estimate_gbp,
                "description": claim.description,
                "notified_after_days": claim.notified_after_days,
                "prior_claims_12m": claim.prior_claims_12m,
                "route": str(decision.route),
                "fraud_score": decision.fraud_score,
                "reason": decision.reason,
            }
        )
        if decision.route is DecisionRoute.HUMAN_REVIEW:
            self._queue.append(
                {
                    "claim_id": claim.claim_id,
                    "status": "queued",
                    "priority": "high" if (decision.fraud_score or 0) >= 0.6 else "normal",
                    "reason": decision.reason,
                }
            )


class ClaimStore:
    def __init__(
        self,
        sql_server: str | None,
        sql_database: str | None,
        client_id: str | None = None,
        *,
        credential: Any | None = None,
    ) -> None:
        if bool(sql_server) != bool(sql_database):
            raise ValueError("AZURE_SQL_SERVER and AZURE_SQL_DATABASE must be configured together")

        self.sql_server = sql_server
        self.sql_database = sql_database
        self.client_id = client_id
        self.database_kind = "sqlserver" if sql_server else "memory"
        self._memory = InMemoryClaimStore() if self.database_kind == "memory" else None
        self._credential = credential
        self._initialized = False

    def _connect(self):
        if self.database_kind != "sqlserver":
            raise ValueError("Azure SQL is not configured")

        import pyodbc

        if self._credential is None:
            self._credential = DefaultAzureCredential(managed_identity_client_id=self.client_id)
        token = self._credential.get_token("https://database.windows.net/.default")
        token_bytes = token.token.encode("utf-16-le")
        token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
        connection_string = (
            "Driver={ODBC Driver 18 for SQL Server};"
            f"Server=tcp:{self.sql_server},1433;"
            f"Database={self.sql_database};"
            "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30"
        )
        return pyodbc.connect(connection_string, attrs_before={1256: token_struct})

    @classmethod
    def from_environment(cls) -> "ClaimStore":
        return cls(
            os.environ.get("AZURE_SQL_SERVER"),
            os.environ.get("AZURE_SQL_DATABASE"),
            os.environ.get("AZURE_CLIENT_ID"),
        )

    def initialize(self) -> None:
        if self._memory is not None:
            self._memory.initialize()
            self._initialized = True
            return

        with database_span("HEALTH", "azure_sql"):
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT
                            OBJECT_ID(N'dbo.insurance_policies', N'U'),
                            OBJECT_ID(N'dbo.claims', N'U'),
                            OBJECT_ID(N'dbo.human_review_queue', N'U')
                        """
                    )
                    tables = cur.fetchone()
                    if tables is None or not all(tables):
                        raise RuntimeError("Azure SQL schema is not initialized")
        self._initialized = True

    def backend_status(self) -> dict[str, str]:
        if self.database_kind == "memory":
            return {"kind": "memory", "status": "ready"}
        return {
            "kind": "sqlserver",
            "status": "connected" if self._initialized else "not_initialized",
        }

    def get_policy_matches(self, estimate_gbp: float, limit: int = 3) -> list[dict[str, Any]]:
        if self._memory is not None:
            return self._memory.get_policy_matches(estimate_gbp, limit=limit)
        with database_span("SELECT", "insurance_policies"):
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT TOP (?) policy_code, policy_name, coverage_limit_gbp, deductible_gbp, description, coverage_type
                        FROM dbo.insurance_policies
                        WHERE coverage_limit_gbp >= ?
                        ORDER BY coverage_limit_gbp DESC
                        """,
                        (limit, estimate_gbp),
                    )
                    rows = cur.fetchall()
                    return [
                        {
                            "policy_code": row[0],
                            "policy_name": row[1],
                            "coverage_limit_gbp": float(row[2]),
                            "deductible_gbp": float(row[3]),
                            "description": row[4],
                            "coverage_type": row[5],
                        }
                        for row in rows
                    ]

    def list_human_review_queue(self) -> list[dict[str, Any]]:
        if self._memory is not None:
            return self._memory.list_human_review_queue()
        with database_span("SELECT", "human_review_queue"):
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT claim_id, status, priority, reason, created_at
                        FROM dbo.human_review_queue
                        ORDER BY created_at DESC
                        """
                    )
                    rows = cur.fetchall()
                    return [
                        {
                            "claim_id": row[0],
                            "status": row[1],
                            "priority": row[2],
                            "reason": row[3],
                            "created_at": row[4].isoformat() if row[4] is not None else None,
                        }
                        for row in rows
                    ]

    def record_claim_result(self, claim: Claim, decision: TriageDecision) -> None:
        if self._memory is not None:
            self._memory.record_claim_result(claim, decision)
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                with database_span("MERGE", "claims", claim_id=claim.claim_id):
                    cur.execute(
                        """
                        MERGE INTO dbo.claims AS target
                        USING (VALUES (?, ?, ?, ?, ?, ?, ?, ?)) AS source (
                            claim_id, estimate_gbp, description, notified_after_days, prior_claims_12m,
                            route, fraud_score, reason
                        )
                        ON target.claim_id = source.claim_id
                        WHEN MATCHED THEN
                            UPDATE SET
                                estimate_gbp = source.estimate_gbp,
                                description = source.description,
                                notified_after_days = source.notified_after_days,
                                prior_claims_12m = source.prior_claims_12m,
                                route = source.route,
                                fraud_score = source.fraud_score,
                                reason = source.reason
                        WHEN NOT MATCHED THEN
                            INSERT (
                                claim_id, estimate_gbp, description, notified_after_days, prior_claims_12m,
                                route, fraud_score, reason
                            )
                            VALUES (
                                source.claim_id, source.estimate_gbp, source.description,
                                source.notified_after_days, source.prior_claims_12m,
                                source.route, source.fraud_score, source.reason
                            );
                        """,
                        (
                            claim.claim_id,
                            claim.estimate_gbp,
                            claim.description,
                            claim.notified_after_days,
                            claim.prior_claims_12m,
                            decision.route.value,
                            decision.fraud_score,
                            decision.reason,
                        ),
                    )
                if decision.route is DecisionRoute.HUMAN_REVIEW:
                    with database_span("INSERT", "human_review_queue", claim_id=claim.claim_id):
                        cur.execute(
                            """
                            IF NOT EXISTS (SELECT 1 FROM dbo.human_review_queue WHERE claim_id = ?)
                            BEGIN
                                INSERT INTO dbo.human_review_queue (claim_id, status, priority, reason)
                                VALUES (?, ?, ?, ?)
                            END
                            """,
                            (
                                claim.claim_id,
                                claim.claim_id,
                                "queued",
                                "high" if (decision.fraud_score or 0) >= 0.6 else "normal",
                                decision.reason,
                            ),
                        )
            conn.commit()


def render_review_queue(rows: Iterable[dict[str, Any]]) -> str:
    queue_rows = list(rows)
    if not queue_rows:
        body_rows = "<tr><td colspan='5'>No claims are waiting for human review.</td></tr>"
    else:
        body_rows = "".join(
            (
                "<tr>"
                f"<td>{html.escape(str(row['claim_id']))}</td>"
                f"<td>{html.escape(str(row.get('status', 'queued')))}</td>"
                f"<td>{html.escape(str(row.get('priority', 'normal')))}</td>"
                f"<td>{html.escape(str(row.get('reason', '')))}</td>"
                f"<td>{html.escape(str(row.get('created_at') or 'n/a'))}</td>"
                "</tr>"
            )
            for row in queue_rows
        )
    return f"""
    <!doctype html>
    <html>
      <head>
        <title>Claims Human Review Queue</title>
        <style>
          body {{ font-family: Arial, sans-serif; margin: 2rem; }}
          table {{ border-collapse: collapse; width: 100%; max-width: 1100px; }}
          th, td {{ border: 1px solid #d0d7de; padding: 0.75rem; text-align: left; }}
          th {{ background: #f6f8fa; }}
        </style>
      </head>
      <body>
        <h2>Human Review Queue</h2>
        <table>
          <thead>
            <tr>
              <th>claim_id</th>
              <th>status</th>
              <th>priority</th>
              <th>reason</th>
              <th>created_at</th>
            </tr>
          </thead>
          <tbody>
            {body_rows}
          </tbody>
        </table>
      </body>
    </html>
    """
