from __future__ import annotations

import html
import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from claims_demo.models import Claim, DecisionRoute, TriageDecision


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
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or os.environ.get("DATABASE_URL")
        self.database_kind = self._detect_database_kind(self.database_url)
        self._fallback = InMemoryClaimStore() if not self.database_url else None

    @staticmethod
    def _detect_database_kind(database_url: str | None) -> str:
        if not database_url:
            return "memory"
        normalized = database_url.lower()
        if "mssql" in normalized or "sqlserver" in normalized or "server=" in normalized:
            return "sqlserver"
        raise ValueError("DATABASE_URL must target Azure SQL for this app")

    @staticmethod
    def _sql_server_connection_string(database_url: str) -> str:
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(database_url)
        query = parse_qs(parsed.query)
        driver = query.get("driver", ["{ODBC Driver 18 for SQL Server}"])[0]
        host = parsed.hostname or ""
        port = parsed.port or 1433
        database_name = (parsed.path or "/").lstrip("/")
        username = parsed.username or ""
        password = parsed.password or ""
        pieces = [
            f"Driver={driver}",
            f"Server=tcp:{host},{port}",
            f"Database={database_name}",
        ]
        if username:
            pieces.append(f"UID={username}")
        if password:
            pieces.append(f"PWD={password}")
        for key, values in query.items():
            if key.lower() == "driver":
                continue
            if values:
                pieces.append(f"{key}={values[0]}")
        return ";".join(pieces)

    def _connect(self):
        if self.database_kind == "sqlserver":
            import pyodbc

            connection_string = self.database_url
            if connection_string.startswith(("mssql+pyodbc://", "sqlserver://")):
                connection_string = self._sql_server_connection_string(connection_string)
            return pyodbc.connect(connection_string)

        raise ValueError("This app requires Azure SQL connectivity")

    @classmethod
    def from_environment(cls) -> "ClaimStore":
        return cls(os.environ.get("DATABASE_URL"))

    def initialize(self) -> None:
        if self._fallback is not None:
            self._fallback.initialize()
            return
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if self.database_kind == "sqlserver":
                        cur.execute(
                            """
                            IF OBJECT_ID(N'dbo.insurance_policies', N'U') IS NULL
                            BEGIN
                                CREATE TABLE dbo.insurance_policies (
                                    id INT IDENTITY(1,1) PRIMARY KEY,
                                    policy_code NVARCHAR(100) NOT NULL UNIQUE,
                                    policy_name NVARCHAR(200) NOT NULL,
                                    coverage_limit_gbp DECIMAL(18,2) NOT NULL,
                                    deductible_gbp DECIMAL(18,2) NOT NULL,
                                    description NVARCHAR(MAX) NOT NULL,
                                    coverage_type NVARCHAR(50) NOT NULL
                                );
                            END
                            """
                        )
                        cur.execute(
                            """
                            IF OBJECT_ID(N'dbo.claims', N'U') IS NULL
                            BEGIN
                                CREATE TABLE dbo.claims (
                                    id INT IDENTITY(1,1) PRIMARY KEY,
                                    claim_id NVARCHAR(100) NOT NULL UNIQUE,
                                    estimate_gbp DECIMAL(18,2) NOT NULL,
                                    description NVARCHAR(MAX) NOT NULL,
                                    notified_after_days INT NOT NULL,
                                    prior_claims_12m INT NOT NULL,
                                    route NVARCHAR(50) NOT NULL,
                                    fraud_score DECIMAL(18,4),
                                    reason NVARCHAR(MAX),
                                    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
                                );
                            END
                            """
                        )
                        cur.execute(
                            """
                            IF OBJECT_ID(N'dbo.human_review_queue', N'U') IS NULL
                            BEGIN
                                CREATE TABLE dbo.human_review_queue (
                                    id INT IDENTITY(1,1) PRIMARY KEY,
                                    claim_id NVARCHAR(100) NOT NULL UNIQUE,
                                    status NVARCHAR(50) NOT NULL,
                                    priority NVARCHAR(50) NOT NULL,
                                    reason NVARCHAR(MAX) NOT NULL,
                                    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
                                );
                            END
                            """
                        )
                    else:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS insurance_policies (
                                id SERIAL PRIMARY KEY,
                                policy_code TEXT UNIQUE NOT NULL,
                                policy_name TEXT NOT NULL,
                                coverage_limit_gbp NUMERIC NOT NULL,
                                deductible_gbp NUMERIC NOT NULL,
                                description TEXT NOT NULL,
                                coverage_type TEXT NOT NULL
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS claims (
                                id SERIAL PRIMARY KEY,
                                claim_id TEXT UNIQUE NOT NULL,
                                estimate_gbp NUMERIC NOT NULL,
                                description TEXT NOT NULL,
                                notified_after_days INTEGER NOT NULL,
                                prior_claims_12m INTEGER NOT NULL,
                                route TEXT NOT NULL,
                                fraud_score NUMERIC,
                                reason TEXT,
                                created_at TIMESTAMPTZ DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS human_review_queue (
                                id SERIAL PRIMARY KEY,
                                claim_id TEXT UNIQUE NOT NULL,
                                status TEXT NOT NULL,
                                priority TEXT NOT NULL,
                                reason TEXT NOT NULL,
                                created_at TIMESTAMPTZ DEFAULT NOW()
                            );
                            """
                        )
        except Exception:
            self._fallback = InMemoryClaimStore()
            self._fallback.initialize()

    def get_policy_matches(self, estimate_gbp: float, limit: int = 3) -> list[dict[str, Any]]:
        if self._fallback is not None:
            return self._fallback.get_policy_matches(estimate_gbp, limit=limit)
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if self.database_kind == "sqlserver":
                        cur.execute(
                            """
                            SELECT TOP (?) policy_code, policy_name, coverage_limit_gbp, deductible_gbp, description, coverage_type
                            FROM dbo.insurance_policies
                            WHERE coverage_limit_gbp >= ?
                            ORDER BY coverage_limit_gbp DESC
                            """,
                            (limit, estimate_gbp),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT policy_code, policy_name, coverage_limit_gbp, deductible_gbp, description, coverage_type
                            FROM insurance_policies
                            WHERE coverage_limit_gbp >= %s
                            ORDER BY coverage_limit_gbp DESC
                            LIMIT %s
                            """,
                            (estimate_gbp, limit),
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
        except Exception:
            self._fallback = InMemoryClaimStore()
            return self._fallback.get_policy_matches(estimate_gbp, limit=limit)

    def list_human_review_queue(self) -> list[dict[str, Any]]:
        if self._fallback is not None:
            return self._fallback.list_human_review_queue()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if self.database_kind == "sqlserver":
                        cur.execute(
                            """
                            SELECT claim_id, status, priority, reason, created_at
                            FROM dbo.human_review_queue
                            ORDER BY created_at DESC
                            """
                        )
                    else:
                        cur.execute(
                            """
                            SELECT claim_id, status, priority, reason, created_at
                            FROM human_review_queue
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
        except Exception:
            self._fallback = InMemoryClaimStore()
            return self._fallback.list_human_review_queue()

    def record_claim_result(self, claim: Claim, decision: TriageDecision) -> None:
        if self._fallback is not None:
            self._fallback.record_claim_result(claim, decision)
            return
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if self.database_kind == "sqlserver":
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
                                str(decision.route),
                                decision.fraud_score,
                                decision.reason,
                            ),
                        )
                        if decision.route is DecisionRoute.HUMAN_REVIEW:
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
                    else:
                        cur.execute(
                            """
                            INSERT INTO claims (
                                claim_id, estimate_gbp, description, notified_after_days, prior_claims_12m,
                                route, fraud_score, reason
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (claim_id) DO UPDATE SET
                                estimate_gbp = EXCLUDED.estimate_gbp,
                                description = EXCLUDED.description,
                                notified_after_days = EXCLUDED.notified_after_days,
                                prior_claims_12m = EXCLUDED.prior_claims_12m,
                                route = EXCLUDED.route,
                                fraud_score = EXCLUDED.fraud_score,
                                reason = EXCLUDED.reason
                            """,
                            (
                                claim.claim_id,
                                claim.estimate_gbp,
                                claim.description,
                                claim.notified_after_days,
                                claim.prior_claims_12m,
                                str(decision.route),
                                decision.fraud_score,
                                decision.reason,
                            ),
                        )
                        if decision.route is DecisionRoute.HUMAN_REVIEW:
                            cur.execute(
                                """
                                INSERT INTO human_review_queue (claim_id, status, priority, reason)
                                VALUES (%s, %s, %s, %s)
                                ON CONFLICT (claim_id) DO NOTHING
                                """,
                                (
                                    claim.claim_id,
                                    "queued",
                                    "high" if (decision.fraud_score or 0) >= 0.6 else "normal",
                                    decision.reason,
                                ),
                            )
            conn.commit()
        except Exception:
            self._fallback = InMemoryClaimStore()
            self._fallback.record_claim_result(claim, decision)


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
