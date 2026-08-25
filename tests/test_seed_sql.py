from __future__ import annotations

import pytest

from scripts.seed_sql import _identity_sid_hex, _provision_identity


def test_identity_sid_uses_sql_uniqueidentifier_byte_order() -> None:
    assert _identity_sid_hex("00112233-4455-6677-8899-aabbccddeeff") == (
        "33221100554477668899aabbccddeeff"
    )


def test_identity_provisioning_is_idempotent_and_least_privileged() -> None:
    statements: list[str] = []

    class Cursor:
        def execute(self, statement: str) -> None:
            statements.append(statement)

    _provision_identity(
        Cursor(),
        "claims-demo-prod-id",
        "00112233-4455-6677-8899-aabbccddeeff",
    )

    sql = "\n".join(statements)
    assert "DATABASE_PRINCIPAL_ID" in sql
    assert "CREATE USER [claims-demo-prod-id] WITH SID = 0x33221100554477668899aabbccddeeff, TYPE = E" in sql
    assert "ALTER ROLE db_datareader ADD MEMBER [claims-demo-prod-id]" in sql
    assert "ALTER ROLE db_datawriter ADD MEMBER [claims-demo-prod-id]" in sql
    assert "db_owner" not in sql
    assert "db_ddladmin" not in sql


def test_identity_provisioning_rejects_unsafe_identifier() -> None:
    with pytest.raises(ValueError, match="identity name"):
        _provision_identity(object(), "bad]; DROP TABLE claims;--", "00112233-4455-6677-8899-aabbccddeeff")