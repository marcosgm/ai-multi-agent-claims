from __future__ import annotations

import os
from typing import Any

import psycopg


SEED_POLICIES = [
    (
        "AUTO-PLUS",
        "Auto Plus",
        10_000,
        250,
        "Vehicle damage and third-party cover for standard claims.",
        "motor",
    ),
    (
        "AUTO-PREMIUM",
        "Auto Premium",
        25_000,
        500,
        "Enhanced motor cover for high-value and multi-vehicle claims.",
        "motor",
    ),
    (
        "HOME-CORE",
        "Home Core",
        15_000,
        300,
        "Standard home insurance for moderate property and contents claims.",
        "home",
    ),
    (
        "HOME-PLUS",
        "Home Plus",
        35_000,
        750,
        "Comprehensive home cover for larger property claims and higher deductibles.",
        "home",
    ),
]


def main() -> None:
    database_url = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/claims_demo")
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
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
            for policy in SEED_POLICIES:
                cur.execute(
                    """
                    INSERT INTO insurance_policies (
                        policy_code, policy_name, coverage_limit_gbp, deductible_gbp, description, coverage_type
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (policy_code) DO UPDATE SET
                        policy_name = EXCLUDED.policy_name,
                        coverage_limit_gbp = EXCLUDED.coverage_limit_gbp,
                        deductible_gbp = EXCLUDED.deductible_gbp,
                        description = EXCLUDED.description,
                        coverage_type = EXCLUDED.coverage_type
                    """,
                    policy,
                )
        conn.commit()
    print("Seeded Postgres policy data and schema.")


if __name__ == "__main__":
    main()
