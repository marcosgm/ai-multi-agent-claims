from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_bicep_provisions_foundry_and_azure_sql() -> None:
    bicep = (ROOT / "infra" / "main.bicep").read_text(encoding="utf-8")
    deploy_script = (ROOT / "scripts" / "Deploy-Azure.ps1").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "resource foundryAccount 'Microsoft.CognitiveServices/accounts@" in bicep
    assert "resource foundryProject 'Microsoft.CognitiveServices/accounts/projects@" in bicep
    assert "foundryProject.properties.endpoints['AI Foundry API']" in bicep
    assert "resource sqlServer 'Microsoft.Sql/servers@" in bicep
    assert "param sqlLocation string = location" in bicep
    assert "location: sqlLocation" in bicep
    assert "name: 'AZURE_SQL_SERVER'" in bicep
    assert "name: 'AZURE_SQL_DATABASE'" in bicep
    assert "name: 'DATABASE_URL'" not in bicep
    assert "name: 'database-url'" not in bicep
    assert "[string]$SqlAdminPassword" in deploy_script
    assert "[string]$SqlLocation = ''" in deploy_script
    assert "az provider register --namespace Microsoft.Sql" in deploy_script
    assert "AZURE_SQL_APP_IDENTITY_NAME" in deploy_script
    assert "AZURE_SQL_APP_IDENTITY_CLIENT_ID" in deploy_script
    assert "packages.microsoft.com" in dockerfile
    assert "ACCEPT_EULA=Y" in dockerfile
    assert "msodbcsql18" in dockerfile
    assert "odbcinst -q -d" in dockerfile


def test_kql_includes_agent_to_sql_demo_queries() -> None:
    queries = (ROOT / "infra" / "queries.kql").read_text(encoding="utf-8")

    assert "tool.policy_lookup" in queries
    assert "db.query insurance_policies" in queries
    assert "db.write claims" in queries
    assert "db.write human_review_queue" in queries
    assert "operation_Id" in queries
    assert "success" in queries
