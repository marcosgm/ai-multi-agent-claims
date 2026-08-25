# Claims Agent Observability Demo

This is a FastAPI claims triage demo for demonstrating agent telemetry with OpenTelemetry, Azure Monitor, and Application Insights. It uses a synthetic Azure SQL policy catalog, never approves payments, and does not connect to customer or external production policy/fraud systems.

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
  -AgentRuntime "foundry" `
  -ImageTag "v1"
```

The current production runtime uses Foundry. The script also supports the synthetic runtime for local/test runs:

```powershell
./scripts/Deploy-Azure.ps1 `
  -ResourceGroup "rg-claims-demo-prod" `
  -Location "eastus" `
  -AppName "claims-demo-prod" `
  -AgentRuntime "synthetic" `
  -ImageTag "v1"
```

The script prompts for the Azure SQL administrator password only for resource creation and database bootstrap. It provisions the Container App managed identity as a contained database user, then the running app connects passwordlessly with `DefaultAzureCredential`. The bootstrap password is not stored in Container Apps configuration or tracked files.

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
$sqlPassword = "ChangeMe!123456"
az deployment group create `
  --resource-group $rg `
  --template-file infra/main.bicep `
  --parameters `
    location=$loc `
    appName=claims-demo-prod `
    containerImage="$acrLoginServer/claims-demo:$tag" `
    agentRuntime=foundry `
    foundryProjectEndpoint="https://<resource>.services.ai.azure.com/api/projects/<project>" `
    coordinatorModel=gpt-4.1 `
    specialistModel=gpt-4.1-mini `
    sqlAdminPassword=$sqlPassword
```

The deployed production stack uses Azure SQL for persistence and a Foundry runtime for orchestration; the script still supports the synthetic path for local validation.

### Step 4: bootstrap Azure SQL

`Deploy-Azure.ps1` creates the tables, seeds sample policies, and grants the Container App identity `db_datareader` and `db_datawriter`. The running container receives only `AZURE_SQL_SERVER`, `AZURE_SQL_DATABASE`, and `AZURE_CLIENT_ID`; it never receives the SQL administrator password.

Use `-SkipSeed` only when those tables, policies, and identity grants have already been provisioned independently. A configured SQL backend that cannot authenticate or find the required schema fails application startup instead of switching to memory.

### Step 5: smoke test the Azure deployment

```powershell
Invoke-RestMethod -Method Get -Uri "https://<container-app-fqdn>/healthz"
Invoke-RestMethod -Method Get -Uri "https://<container-app-fqdn>/human-review"
```

Production health should include `"database":{"kind":"sqlserver","status":"connected"}`. Local runs without Azure SQL settings intentionally report `memory/ready`.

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

Set `APPLICATIONINSIGHTS_CONNECTION_STRING` before startup to export telemetry to Azure Monitor. Agent and tool spans export allowlisted claim, agent, route, tool, and match-count attributes. Database spans export only stable database system, namespace, operation, collection, and port attributes. The application never exports access tokens, connection strings, SQL hostnames, raw SQL, claim descriptions, policy descriptions, prompts, or completions.

Each specialist deterministically performs policy lookup, producing the trace `agent.<specialist> -> tool.policy_lookup -> db.query insurance_policies`. Claim persistence produces `db.write claims`; human-review decisions also produce `db.write human_review_queue`. Use `infra\queries.kql` in Application Insights Logs to inspect an end-to-end operation, SQL latency and failures, specialist lookups, route distribution, and load-test runs.

## Runtime selection and AI triage

The application defaults to the AI-backed Foundry path whenever a Foundry project endpoint is configured and `AGENT_RUNTIME` is not explicitly set.

This means the production default behavior is:

- `triage` is delegated to the Foundry coordinator model
- the coordinator decides whether to route to `fraud_agent` or `settlement_agent`
- specialist agents perform the detailed risk/settlement assessment
- high-risk or high-value outcomes still route to human review, never auto-approval

The decision order is:

1. if `AGENT_RUNTIME=synthetic` → use the deterministic local rules
2. else if `AGENT_RUNTIME=foundry` → use the Foundry AI runtime
3. else if `FOUNDRY_PROJECT_ENDPOINT` is set → default to Foundry AI triage
4. otherwise → fall back to the synthetic runtime

This keeps local testing simple while making production AI-first by default.

## Foundry setup

The Foundry adapter expects a project endpoint and uses managed identity:

```powershell
$env:FOUNDRY_PROJECT_ENDPOINT = "https://<foundry-resource>.services.ai.azure.com/api/projects/<project>"
$env:FOUNDRY_COORDINATOR_MODEL = "gpt-4.1"
$env:FOUNDRY_SPECIALIST_MODEL = "gpt-4.1-mini"
```

No API keys are read or stored.

## Implementation status

Implemented:

- Azure Container Apps deployment with a user-assigned managed identity.
- Microsoft Foundry coordinator (`gpt-4.1`) and specialist (`gpt-4.1-mini`) agents.
- OpenTelemetry behavior spans, Azure Monitor export, and Application Insights GenAI tracing.
- Passwordless managed-identity Azure SQL policy lookup and durable claim/review persistence.
- Explicit coordinator-to-specialist routing, synthetic-only API, and bounded synthetic load generator.

Intentional prototype gap: workflow checkpointing is not included. Claim outcomes and the human-review queue are durable in Azure SQL, while in-flight agent execution remains request-scoped.

The current Agent Framework package does not expose the article's `HandoffBuilder`, so the prototype uses explicit, traced coordinator-to-specialist routing instead.

## Deployment and operations notes

The deployed prototype runs on Azure Container Apps with:

- A user-assigned managed identity selected through `AZURE_CLIENT_ID`.
- `AGENT_RUNTIME=foundry`.
- `AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING=true` for Agent Framework GenAI spans.
- A Foundry `gpt-4.1` coordinator and `gpt-4.1-mini` specialist deployment in the active production environment.
- Application Insights configured through the `APPLICATIONINSIGHTS_CONNECTION_STRING` Container Apps secret.

The Container App identity needs both `Foundry User` on the Foundry project and `Cognitive Services OpenAI User` on the Foundry account. Do not replace this with an API key.

Application Insights receives the application behavior spans `agent.triage`, `agent.fraud_agent`, and `agent.settlement_agent`, along with Agent Framework spans such as `invoke_agent triage` and model spans such as `chat gpt-4.1` and `chat gpt-4.1-mini`.

### Current load-test capacity

A 200-request mixed synthetic run at concurrency 10 produced 53 successful responses and 147 model rate-limit failures. The `gpt-4.1-mini` specialist deployment was configured at 20k TPM / 20 RPM and returned HTTP 429 responses under that load. Increase specialist deployment capacity and add application-level retry/backoff before repeating this level of test traffic.
