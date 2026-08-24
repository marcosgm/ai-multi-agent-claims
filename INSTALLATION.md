# Installation

This guide supports two deployment paths:

1. Deploy `infra/main.bicep`, which creates monitoring, Container Apps, a user-assigned identity, and PostgreSQL.
2. Use Azure CLI to bootstrap the monitoring and Foundry resources used by the current prototype.

Do not put subscription IDs, tenant IDs, resource IDs, endpoint URLs, connection strings, or passwords in tracked files. Sign in with the intended tenant and select the intended subscription before running either path.

## Prerequisites

```powershell
az login --tenant <tenant-id>
az account set --subscription <subscription-id>

az extension add --name containerapp --upgrade --only-show-errors
az extension add --name application-insights --upgrade --only-show-errors

az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.CognitiveServices --wait
az provider register --namespace Microsoft.DocumentDB --wait
az provider register --namespace Microsoft.OperationalInsights --wait
az provider register --namespace Microsoft.Insights --wait
```

Confirm the selected context:

```powershell
az account show --query "{subscription:id,tenant:tenantId,user:user.name}" -o json
```

## Validate the Bicep template

```powershell
az bicep build --file infra/main.bicep
```

`infra/main.parameters.json` is an example only. It contains a placeholder PostgreSQL password and must not be used unchanged or committed with a real password.

## Deploy the Bicep template

The Bicep template creates a Log Analytics workspace, workspace-based Application Insights, a user-assigned identity, a Container Apps environment, a public Container App, PostgreSQL Flexible Server, its database, and an Azure-services firewall rule.

Create a resource group:

```powershell
$resourceGroup = "<resource-group>"
$location = "<azure-region>"

az group create --name $resourceGroup --location $location
```

Deploy with secure parameters supplied at execution time:

```powershell
$postgresPassword = Read-Host -AsSecureString "PostgreSQL administrator password"
$postgresPasswordPlaintext = [System.Net.NetworkCredential]::new("", $postgresPassword).Password

az deployment group create `
  --resource-group $resourceGroup `
  --template-file infra/main.bicep `
  --parameters `
    location=$location `
    appName="<app-name>" `
    containerImage="<registry>.azurecr.io/<repository>:<tag>" `
    agentRuntime="foundry" `
    foundryProjectEndpoint="https://<foundry-account>.services.ai.azure.com/api/projects/<project>" `
    coordinatorModel="gpt-4o" `
    specialistModel="gpt-4.1-mini" `
    postgresAdminLogin="<admin-login>" `
    postgresAdminPassword=$postgresPasswordPlaintext
```

Clear the plaintext variable after deployment:

```powershell
Remove-Variable postgresPasswordPlaintext
```

### Bicep deployment caveats

The template is a useful bootstrap starting point but differs from the deployed prototype:

- It requires an externally built image and does not create an Azure Container Registry or assign `AcrPull`.
- It provisions PostgreSQL, while the current application remains stateless and does not consume `DATABASE_URL`.
- It stores the Application Insights connection string as a normal Container App environment variable. Treat the connection string as sensitive; use a Container Apps secret for production.
- Its PostgreSQL firewall rule spans `0.0.0.0` through `255.255.255.255`. Restrict this before production use.
- It does not create a Foundry account/project, model deployments, or the two Foundry runtime role assignments. Use the CLI bootstrap below for those dependencies.

The template's output `applicationInsightsConnectionString` is sensitive. Do not save it in source control or echo it into a terminal transcript.

## Azure CLI bootstrap equivalent

The commands below are the equivalent bootstrap sequence for the Container Apps and Foundry resources used by this prototype. They deliberately do **not** create PostgreSQL; the deployed service is currently stateless.

Set names for a new environment:

```powershell
$resourceGroup = "<resource-group>"
$location = "<azure-region>"
$workspace = "<log-analytics-workspace>"
$appInsights = "<application-insights-resource>"
$registry = "<globally-unique-acr-name>"
$identity = "<user-assigned-identity>"
$environment = "<container-app-environment>"
$containerApp = "<container-app>"
$foundry = "<globally-unique-foundry-account>"
$project = "<foundry-project>"
```

Create observability, registry, identity, and Container Apps infrastructure:

```powershell
az group create --name $resourceGroup --location $location

az monitor log-analytics workspace create `
  --resource-group $resourceGroup `
  --workspace-name $workspace `
  --location $location

$workspaceResourceId = az monitor log-analytics workspace show `
  --resource-group $resourceGroup `
  --workspace-name $workspace `
  --query id -o tsv

az monitor app-insights component create `
  --app $appInsights `
  --resource-group $resourceGroup `
  --location $location `
  --kind web `
  --workspace $workspaceResourceId

az acr create `
  --name $registry `
  --resource-group $resourceGroup `
  --sku Basic `
  --admin-enabled false

az identity create `
  --name $identity `
  --resource-group $resourceGroup `
  --location $location

$identityResourceId = az identity show `
  --name $identity `
  --resource-group $resourceGroup `
  --query id -o tsv

$identityPrincipalId = az identity show `
  --name $identity `
  --resource-group $resourceGroup `
  --query principalId -o tsv

$identityClientId = az identity show `
  --name $identity `
  --resource-group $resourceGroup `
  --query clientId -o tsv

$registryResourceId = az acr show `
  --name $registry `
  --resource-group $resourceGroup `
  --query id -o tsv

az role assignment create `
  --assignee-object-id $identityPrincipalId `
  --assignee-principal-type ServicePrincipal `
  --role AcrPull `
  --scope $registryResourceId

$workspaceCustomerId = az monitor log-analytics workspace show `
  --resource-group $resourceGroup `
  --workspace-name $workspace `
  --query customerId -o tsv

$workspaceKey = az monitor log-analytics workspace get-shared-keys `
  --resource-group $resourceGroup `
  --workspace-name $workspace `
  --query primarySharedKey -o tsv

az containerapp env create `
  --name $environment `
  --resource-group $resourceGroup `
  --location $location `
  --logs-destination log-analytics `
  --logs-workspace-id $workspaceCustomerId `
  --logs-workspace-key $workspaceKey
```

Build the image remotely. This avoids requiring Docker on the local machine:

```powershell
az acr build `
  --registry $registry `
  --resource-group $resourceGroup `
  --image claims-observability:0.1.0 `
  .
```

## Create and configure Microsoft Foundry

Create the Foundry account with a custom domain before creating its project:

```powershell
az cognitiveservices account create `
  --name $foundry `
  --resource-group $resourceGroup `
  --location $location `
  --kind AIServices `
  --sku S0 `
  --assign-identity

az cognitiveservices account update `
  --name $foundry `
  --resource-group $resourceGroup `
  --custom-domain $foundry

az cognitiveservices account project create `
  --name $foundry `
  --project-name $project `
  --resource-group $resourceGroup `
  --location $location `
  --display-name "Claims Observability Demo" `
  --description "Synthetic claims agent observability prototype"
```

Deploy the models:

```powershell
az cognitiveservices account deployment create `
  --name $foundry `
  --resource-group $resourceGroup `
  --deployment-name gpt-4o `
  --model-name gpt-4o `
  --model-version 2024-11-20 `
  --model-format OpenAI `
  --sku-capacity 10 `
  --sku-name GlobalStandard

az cognitiveservices account deployment create `
  --name $foundry `
  --resource-group $resourceGroup `
  --deployment-name gpt-4.1-mini `
  --model-name gpt-4.1-mini `
  --model-version 2025-04-14 `
  --model-format OpenAI `
  --sku-capacity 20 `
  --sku-name GlobalStandard
```

`gpt-4o-mini` version `2024-07-18` was unavailable for new deployment when this prototype was built because it was deprecating. Check the current regional catalog before choosing versions:

```powershell
az cognitiveservices model list `
  --location $location `
  --query "[?model.name=='gpt-4o' || model.name=='gpt-4.1-mini']"
```

Assign the Container App identity the minimum runtime roles:

```powershell
$foundryResourceId = az cognitiveservices account show `
  --name $foundry `
  --resource-group $resourceGroup `
  --query id -o tsv

$projectResourceId = az cognitiveservices account project show `
  --name $foundry `
  --project-name $project `
  --resource-group $resourceGroup `
  --query id -o tsv

az role assignment create `
  --assignee-object-id $identityPrincipalId `
  --assignee-principal-type ServicePrincipal `
  --role "Cognitive Services OpenAI User" `
  --scope $foundryResourceId

az role assignment create `
  --assignee-object-id $identityPrincipalId `
  --assignee-principal-type ServicePrincipal `
  --role "Foundry User" `
  --scope $projectResourceId
```

## Deploy the Foundry-enabled Container App

Retrieve the project endpoint without placing it in a tracked file:

```powershell
$projectDetails = az cognitiveservices account project show `
  --name $foundry `
  --project-name $project `
  --resource-group $resourceGroup `
  -o json | ConvertFrom-Json

$projectEndpoint = $projectDetails.properties.endpoints.'AI Foundry API'

$appInsightsConnectionString = az monitor app-insights component show `
  --app $appInsights `
  --resource-group $resourceGroup `
  --query connectionString -o tsv
```

Create the app. `AZURE_CLIENT_ID` is required because the app has a user-assigned identity:

```powershell
az containerapp create `
  --name $containerApp `
  --resource-group $resourceGroup `
  --environment $environment `
  --image "$registry.azurecr.io/claims-observability:0.1.0" `
  --target-port 8000 `
  --ingress external `
  --user-assigned $identityResourceId `
  --registry-server "$registry.azurecr.io" `
  --registry-identity $identityResourceId `
  --min-replicas 0 `
  --max-replicas 3 `
  --cpu 0.5 `
  --memory 1.0Gi `
  --secrets "appinsights-connection=$appInsightsConnectionString" `
  --env-vars `
    "APPLICATIONINSIGHTS_CONNECTION_STRING=secretref:appinsights-connection" `
    "AGENT_RUNTIME=foundry" `
    "FOUNDRY_PROJECT_ENDPOINT=$projectEndpoint" `
    "FOUNDRY_COORDINATOR_MODEL=gpt-4o" `
    "FOUNDRY_SPECIALIST_MODEL=gpt-4.1-mini" `
    "AZURE_CLIENT_ID=$identityClientId" `
    "AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING=true" `
    "OTEL_SERVICE_NAME=claims-agent-observability"
```

When changing application code, build a new tag and update the app:

```powershell
az acr build `
  --registry $registry `
  --resource-group $resourceGroup `
  --image claims-observability:<new-tag> `
  .

az containerapp update `
  --name $containerApp `
  --resource-group $resourceGroup `
  --image "$registry.azurecr.io/claims-observability:<new-tag>"
```

## Verify

```powershell
$fqdn = az containerapp show `
  --name $containerApp `
  --resource-group $resourceGroup `
  --query properties.configuration.ingress.fqdn -o tsv

Invoke-RestMethod "https://$fqdn/healthz"
```

Use `/docs` for the interactive API, run the bounded `claims-loadtest` CLI for synthetic traffic, and use `infra/queries.kql` in Application Insights Logs to inspect behavior and GenAI spans.
