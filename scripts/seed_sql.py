from __future__ import annotations

import os
import re
import uuid
from urllib.parse import parse_qs, urlparse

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

_SAFE_IDENTITY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _database_kind(database_url: str) -> str:
    normalized = (database_url or "").lower()
    if "mssql" in normalized or "sqlserver" in normalized or "server=" in normalized:
        return "sqlserver"
    raise ValueError("DATABASE_URL must target Azure SQL for this app")


def _get_connection(database_url: str):
    if _database_kind(database_url) == "sqlserver":
        import pyodbc

        if database_url.startswith(("mssql+pyodbc://", "sqlserver://")):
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
            if "encrypt" in {key.lower(): value for key, value in [(item.split("=", 1)[0], item.split("=", 1)[1]) for item in parsed.query.split("&") if "=" in item]}:
                pass
            # Preserve Azure SQL defaults when they are supplied in the URL query string.
            for key, values in query.items():
                normalized_key = key.lower()
                if normalized_key == "driver":
                    continue
                if values:
                    pieces.append(f"{key.capitalize()}={values[0]}")
            return pyodbc.connect(";".join(pieces))
        return pyodbc.connect(database_url)

    raise ValueError("This app requires Azure SQL connectivity")


def _create_schema(cursor, database_kind: str) -> None:
    if database_kind == "sqlserver":
        cursor.execute(
            """
            IF OBJECT_ID(N'dbo.insurance_policies', N'U') IS NULL
            BEGIN
                CREATE TABLE dbo.insurance_policies (
                    id INT IDENTITY(1,1) PRIMARY KEY,
                    policy_code NVARCHAR(100) NOT NULL UNIQUE,
                    policy_name NVARCHAR(200) NOT NULL,
                    coverage_limit_gbp DECIMAL(18, 2) NOT NULL,
                    deductible_gbp DECIMAL(18, 2) NOT NULL,
                    description NVARCHAR(MAX) NOT NULL,
                    coverage_type NVARCHAR(50) NOT NULL
                );
            END
            """
        )
        cursor.execute(
            """
            IF OBJECT_ID(N'dbo.claims', N'U') IS NULL
            BEGIN
                CREATE TABLE dbo.claims (
                    id INT IDENTITY(1,1) PRIMARY KEY,
                    claim_id NVARCHAR(100) NOT NULL UNIQUE,
                    estimate_gbp DECIMAL(18, 2) NOT NULL,
                    description NVARCHAR(MAX) NOT NULL,
                    notified_after_days INT NOT NULL,
                    prior_claims_12m INT NOT NULL,
                    route NVARCHAR(50) NOT NULL,
                    fraud_score DECIMAL(18, 4),
                    reason NVARCHAR(MAX),
                    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
                );
            END
            """
        )
        cursor.execute(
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
        return

    cursor.execute(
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
    cursor.execute(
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
    cursor.execute(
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


def _identity_sid_hex(client_id: str) -> str:
    return uuid.UUID(client_id).bytes_le.hex()


def _provision_identity(cursor, identity_name: str, client_id: str) -> None:
    if not _SAFE_IDENTITY_NAME.fullmatch(identity_name):
        raise ValueError("AZURE_SQL_APP_IDENTITY_NAME is not a safe identity name")

    sid_hex = _identity_sid_hex(client_id)
    cursor.execute(
        f"""
        IF DATABASE_PRINCIPAL_ID(N'{identity_name}') IS NULL
        BEGIN
            CREATE USER [{identity_name}] WITH SID = 0x{sid_hex}, TYPE = E;
        END;
        IF IS_ROLEMEMBER(N'db_datareader', N'{identity_name}') <> 1
        BEGIN
            ALTER ROLE db_datareader ADD MEMBER [{identity_name}];
        END;
        IF IS_ROLEMEMBER(N'db_datawriter', N'{identity_name}') <> 1
        BEGIN
            ALTER ROLE db_datawriter ADD MEMBER [{identity_name}];
        END;
        """
    )


def _upsert_policy(cursor, database_kind: str, policy: tuple) -> None:
    if database_kind == "sqlserver":
        cursor.execute(
            """
            IF EXISTS (SELECT 1 FROM dbo.insurance_policies WHERE policy_code = ?)
            BEGIN
                UPDATE dbo.insurance_policies
                SET policy_name = ?,
                    coverage_limit_gbp = ?,
                    deductible_gbp = ?,
                    description = ?,
                    coverage_type = ?
                WHERE policy_code = ?;
            END
            ELSE
            BEGIN
                INSERT INTO dbo.insurance_policies (
                    policy_code, policy_name, coverage_limit_gbp, deductible_gbp, description, coverage_type
                ) VALUES (?, ?, ?, ?, ?, ?);
            END
            """,
            (policy[0], policy[1], policy[2], policy[3], policy[4], policy[5], policy[0], policy[0], policy[1], policy[2], policy[3], policy[4], policy[5]),
        )
        return

    cursor.execute(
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


def main() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL must be configured for Azure SQL")
    identity_name = os.environ.get("AZURE_SQL_APP_IDENTITY_NAME")
    if not identity_name:
        raise RuntimeError("AZURE_SQL_APP_IDENTITY_NAME must be configured")
    identity_client_id = os.environ.get("AZURE_SQL_APP_IDENTITY_CLIENT_ID")
    if not identity_client_id:
        raise RuntimeError("AZURE_SQL_APP_IDENTITY_CLIENT_ID must be configured")
    db_kind = _database_kind(database_url)
    conn = _get_connection(database_url)
    try:
        cursor = conn.cursor()
        _create_schema(cursor, db_kind)
        for policy in SEED_POLICIES:
            _upsert_policy(cursor, db_kind, policy)
        _provision_identity(cursor, identity_name, identity_client_id)
        conn.commit()
    finally:
        conn.close()
    print(f"Seeded {db_kind} policy data and schema.")


if __name__ == "__main__":
    main()
