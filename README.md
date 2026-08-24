# Claims Agent Observability Demo

This is a synthetic-only FastAPI prototype for demonstrating agent behavior telemetry with OpenTelemetry, Azure Monitor, and Application Insights. It never approves payments and does not connect to customer, policy, or fraud systems.

## Local run

```powershell
.\.venv\Scripts\uvicorn claims_demo.api:app --host 127.0.0.1 --port 8000
```

Send a synthetic claim:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/triage `
  -ContentType application/json `
  -Body '{"claim_id":"demo-001","estimate_gbp":3000,"description":"Synthetic test claim","notified_after_days":15,"prior_claims_12m":2}'
```

To view the human review queue in the browser:

```powershell
Start-Process "http://127.0.0.1:8000/human-review"
```

## Azure deployment (new production version)

This version is designed to run in Azure Container Apps with Azure SQL and Application Insights.

See the production note in [docs/production/azure-prod-deployment-notes.md](docs/production/azure-prod-deployment-notes.md) for the safe, repo-checked deployment pattern.

### Prerequisites

- Azure CLI installed and logged in
- A subscription selected
- Docker or ACR access enabled for image publishing

### One-click deploy script

The repo includes a PowerShell helper that handles the Azure resource group, ACR, image build, Bicep deployment, and optional database seed in one command.

```powershell
./scripts/Deploy-Azure.ps1 `
  -ResourceGroup "rg-claims-demo-prod" `
  -Location "eastus" `
  -AppName "claims-demo-prod" `
  -AgentRuntime "synthetic" `
  -ImageTag "v1"
```

For the Foundry runtime:

```powershell
./scripts/Deploy-Azure.ps1 `
  -ResourceGroup "rg-claims-demo-prod" `
  -Location "eastus" `
  -AppName "claims-demo-prod" `
  -AgentRuntime "foundry" `
  -FoundryProjectEndpoint "https://<resource>.services.ai.azure.com/api/projects/<project>" `
  -ImageTag "v1"
```

The script prompts for the Azure SQL password at runtime and does not write secrets into tracked files.

### Step 1: create a resource group

```powershell
$rg = "rg-claims-demo-prod"
$loc = "eastus"
az group create --name $rg --location $loc
```

### Step 2: build and push the container image

```powershell
$acrName = "claimsdemoprodacr"
$acrLoginServer = "$acrName.azurecr.io"
$tag = "v1"

az acr create --resource-group $rg --name $acrName --sku Basic
az acr build --registry $acrName --image claims-demo:$tag .
```

### Step 3: deploy the Azure infrastructure

```powershell
$postgresPassword = "ChangeMe!123456"
az deployment group create `
  --resource-group $rg `
  --template-file infra/main.bicep `
  --parameters `
    location=$loc `
    appName=claims-demo-prod `
    containerImage="$acrLoginServer/claims-demo:$tag" `
    agentRuntime=synthetic `
    postgresAdminPassword=$postgresPassword
```

For the AI-enabled runtime:

```powershell
az deployment group create `
  --resource-group $rg `
  --template-file infra/main.bicep `
  --parameters `
    location=$loc `
    appName=claims-demo-prod `
    containerImage="$acrLoginServer/claims-demo:$tag" `
    agentRuntime=foundry `
    foundryProjectEndpoint="https://<resource>.services.ai.azure.com/api/projects/<project>" `
    coordinatorModel=gpt-4o `
    specialistModel=gpt-4.1-mini `
    postgresAdminPassword=$postgresPassword
```

### Step 4: seed the Azure SQL database

Once the app is deployed, connect to Azure SQL and run the seed script against the app environment:

```powershell
$env:DATABASE_URL = "mssql+pyodbc://claimsadmin:<password>@<server>.database.windows.net:1433/claims_demo?driver={ODBC Driver 18 for SQL Server}&Encrypt=yes&TrustServerCertificate=no"
.\.venv\Scripts\python scripts\seed_postgres.py
```

### Step 5: smoke test the Azure deployment

```powershell
Invoke-RestMethod -Method Get -Uri "https://<container-app-fqdn>/healthz"
Invoke-RestMethod -Method Get -Uri "https://<container-app-fqdn>/human-review"
```

## Safe load generator

Preview generated claims without sending requests:

```powershell
.\.venv\Scripts\claims-loadtest --base-url http://localhost:8000/triage --requests 12 --scenario mixed
```

To send requests, specify `--execute`. The tool limits execution to 500 requests and concurrency 10, and only permits `localhost` targets unless a host is explicitly allowlisted.

```powershell
.\.venv\Scripts\claims-loadtest `
  --base-url https://<container-app-fqdn>/triage `
  --allow-host <container-app-fqdn> `
  --requests 30 `
  --concurrency 3 `
  --scenario mixed `
  --execute
```

## Telemetry

Set `APPLICATIONINSIGHTS_CONNECTION_STRING` before startup to export telemetry to Azure Monitor. The application exports only `claim.id`, `agent.name`, `agent.role`, and `decision.route`; it never exports the claim description, prompt, or completion.

Use `infra\queries.kql` in Application Insights Logs to analyze route distribution, agent latency, synthetic load-test runs, and failures.

## Foundry setup

The Foundry adapter expects a project endpoint and uses managed identity:

```powershell
$env:FOUNDRY_PROJECT_ENDPOINT = "https://<foundry-resource>.services.ai.azure.com/api/projects/<project>"
$env:FOUNDRY_COORDINATOR_MODEL = "gpt-4o"
$env:FOUNDRY_SPECIALIST_MODEL = "gpt-4.1-mini"
```

No API keys are read or stored.

## Implementation status

Implemented:

- Azure Container Apps deployment with a user-assigned managed identity.
- Microsoft Foundry coordinator (`gpt-4o`) and specialist (`gpt-4.1-mini`) agents.
- OpenTelemetry behavior spans, Azure Monitor export, and Application Insights GenAI tracing.
- Explicit coordinator-to-specialist routing, synthetic-only API, and bounded synthetic load generator.

Intentional prototype gaps:

- Infrastructure is currently deployed through Azure CLI commands; Bicep infrastructure definitions are not included.
- Workflow checkpointing and Cosmos DB persistence are not included; requests are stateless.

The current Agent Framework package does not expose the article's `HandoffBuilder`, so the prototype uses explicit, traced coordinator-to-specialist routing instead.

## Deployment and operations notes

The deployed prototype runs on Azure Container Apps with:

- A user-assigned managed identity selected through `AZURE_CLIENT_ID`.
- `AGENT_RUNTIME=foundry`.
- `AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING=true` for Agent Framework GenAI spans.
- A Foundry `gpt-4o` coordinator and `gpt-4.1-mini` specialist deployment. The original `gpt-4o-mini` catalog version was unavailable for new deployment because it was deprecating.
- Application Insights configured through the `APPLICATIONINSIGHTS_CONNECTION_STRING` Container Apps secret.

The Container App identity needs both `Foundry User` on the Foundry project and `Cognitive Services OpenAI User` on the Foundry account. Do not replace this with an API key.

Application Insights receives the application behavior spans `agent.triage`, `agent.fraud_agent`, and `agent.settlement_agent`, along with Agent Framework spans such as `invoke_agent triage` and model spans such as `chat gpt-4o` and `chat gpt-4.1-mini`.

### Current load-test capacity

A 200-request mixed synthetic run at concurrency 10 produced 53 successful responses and 147 model rate-limit failures. The `gpt-4.1-mini` specialist deployment was configured at 20k TPM / 20 RPM and returned HTTP 429 responses under that load. Increase specialist deployment capacity and add application-level retry/backoff before repeating this level of test traffic.
