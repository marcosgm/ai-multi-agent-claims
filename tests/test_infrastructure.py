from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_bicep_provisions_foundry_and_azure_sql() -> None:
    bicep = (ROOT / "infra" / "main.bicep").read_text(encoding="utf-8")
    deploy_script = (ROOT / "scripts" / "Deploy-Azure.ps1").read_text(encoding="utf-8")

    assert "resource foundryAccount 'Microsoft.CognitiveServices/accounts@" in bicep
    assert "resource foundryProject 'Microsoft.CognitiveServices/accounts/projects@" in bicep
    assert "foundryProject.properties.endpoints['AI Foundry API']" in bicep
    assert "resource sqlServer 'Microsoft.Sql/servers@" in bicep
    assert "param sqlLocation string = location" in bicep
    assert "location: sqlLocation" in bicep
    assert "mssql+pyodbc://" in bicep
    assert "[string]$SqlAdminPassword" in deploy_script
    assert "[string]$SqlLocation = ''" in deploy_script
    assert "az provider register --namespace Microsoft.Sql" in deploy_script
