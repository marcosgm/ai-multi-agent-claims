# Azure production deployment notes

This document captures the repo-safe deployment pattern for the claims observability demo without storing live Azure identifiers, secrets, or connection strings in source control.

## Safety rules

- Never commit subscription IDs, tenant IDs, client IDs, principal IDs, resource IDs, or connection strings.
- Never commit passwords or admin credentials.
- Only keep placeholders such as `<azure-region>`, `<app-name>`, or `<registry>` in repo files.
- Prompt for secrets at runtime instead of storing them in tracked files.

## Required production configuration

The production deployment keeps most Azure resources in the main app region and uses a separate Azure SQL server location only when a region constraint requires it.

Recommended pattern:

- `location`: app resources such as Container Apps, Log Analytics, App Insights, managed identity, and Foundry resources
- `sqlLocation`: Azure SQL server and database region, set independently when needed
- `sqlAdminPassword`: supplied interactively at deployment time

## Example deployment command

```powershell
./scripts/Deploy-Azure.ps1 `
  -ResourceGroup "<resource-group>" `
  -Location "<azure-region>" `
  -SqlLocation "centralus" `
  -AppName "<app-name>" `
  -AgentRuntime "synthetic" `
  -ImageTag "v1"
```

This pattern preserves the existing app resources while moving only the SQL server and database when required.

## Production smoke check

After deployment, validate the live app with requests such as:

```powershell
$base = "https://<container-app-fqdn>"
Invoke-RestMethod -Method Get -Uri "$base/healthz"
Invoke-RestMethod -Method Post -Uri "$base/triage" -ContentType "application/json" -Body '{"claim_id":"sample-001","estimate_gbp":18000,"description":"Kitchen water leak and damaged cabinets","notified_after_days":22,"prior_claims_12m":1}'
Invoke-WebRequest -Method Get -Uri "$base/human-review"
```

## Data loading

The sample policy data should be loaded only from a runtime environment where the SQL ODBC driver is installed and the Azure firewall allows traffic.

Use the runtime-only database URL pattern below, replacing placeholders at execution time only:

```powershell
$env:DATABASE_URL = "mssql+pyodbc://<admin-user>:<password>@<sql-server>.database.windows.net:1433/<database>?driver={SQL Server}&Encrypt=yes&TrustServerCertificate=no"
.\.venv\Scripts\python .\scripts\seed_postgres.py
```

## Important notes

- The repo should never retain live values for SQL hostnames, resource IDs, client IDs, principal IDs, endpoint URLs, tenant IDs, subscription IDs, or passwords.
- The production environment must be secured with the minimum required firewall rules before long-term use.
- Application Insights and other monitoring configuration values should be injected at runtime, not committed.
