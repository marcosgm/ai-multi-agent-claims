param(
    [Parameter()]
    [string]$ResourceGroup = 'rg-claims-demo-observability',

    [Parameter()]
    [string]$Location = 'eastus',

    [Parameter()]
    [string]$SqlLocation = '',

    [Parameter()]
    [string]$AppName = 'claims-demo-prod',

    [Parameter()]
    [string]$AcrName = '',

    [Parameter()]
    [string]$ImageTag = 'v1',

    [Parameter()]
    [ValidateSet('synthetic', 'foundry')]
    [string]$AgentRuntime = 'synthetic',

    [Parameter()]
    [string]$FoundryProjectEndpoint = '',

    [Parameter()]
    [string]$CoordinatorModel = 'gpt-4.1',

    [Parameter()]
    [string]$SpecialistModel = 'gpt-4.1-mini',

    [Parameter()]
    [string]$FoundryAccountName = '',

    [Parameter()]
    [string]$FoundryProjectName = 'claims-demo',

    [Parameter()]
    [string]$SqlAdminLogin = 'claimsadmin',

    [Parameter()]
    [string]$SqlAdminPassword = '',

    [Parameter()]
    [string]$SqlDatabaseName = 'claims_demo',

    [Parameter()]
    [switch]$SkipSeed
)

function Get-PlainTextPassword {
    param(
        [System.Security.SecureString]$SecurePassword
    )

    if ($null -eq $SecurePassword) {
        throw 'Password was not provided.'
    }

    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecurePassword)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI is required but was not found in PATH. Install it from https://learn.microsoft.com/cli/azure/install-azure-cli.'
}

try {
    az account show --output none | Out-Null
}
catch {
    throw 'Azure CLI is not logged in. Run `az login` and select the intended subscription before re-running this script.'
}

if ($AgentRuntime -eq 'foundry') {
    if ([string]::IsNullOrWhiteSpace($FoundryAccountName)) {
        $suffix = [System.Guid]::NewGuid().ToString('N').Substring(0, 8)
        $FoundryAccountName = ('claimsdemo' + $suffix).ToLowerInvariant()
        $FoundryAccountName = $FoundryAccountName.Substring(0, [Math]::Min(24, $FoundryAccountName.Length))
    }

    if ($FoundryAccountName -notmatch '^[a-z0-9]+$') {
        throw 'FoundryAccountName may only contain lowercase letters and numbers.'
    }

    if ([string]::IsNullOrWhiteSpace($FoundryProjectEndpoint)) {
        $projectEndpoint = ''
    }
}

if ([string]::IsNullOrWhiteSpace($AcrName)) {
    $suffix = [System.Guid]::NewGuid().ToString('N').Substring(0, 8)
    $AcrName = ($AppName.Replace('-', '') + $suffix).ToLowerInvariant()
    $AcrName = $AcrName.Substring(0, [Math]::Min(45, $AcrName.Length))
}

if ($AcrName -notmatch '^[a-z0-9]+$') {
    throw 'AcrName can contain only lowercase letters and numbers. Use a value like claimsdemoprodacr.'
}

if ([string]::IsNullOrWhiteSpace($SqlAdminPassword)) {
    $securePassword = Read-Host 'Enter the Azure SQL administrator password (not stored in the repo)' -AsSecureString
    $SqlAdminPassword = Get-PlainTextPassword -SecurePassword $securePassword
}

if ([string]::IsNullOrWhiteSpace($SqlLocation)) {
    $SqlLocation = $Location
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$acrLoginServer = "$AcrName.azurecr.io"
$containerImage = "$acrLoginServer/claims-demo:$ImageTag"

Write-Host 'Ensuring the required Azure CLI extensions are available...'
az extension add --name containerapp --upgrade --only-show-errors | Out-Null
az extension add --name application-insights --upgrade --only-show-errors | Out-Null

Write-Host 'Registering required Azure resource providers...'
az provider register --namespace Microsoft.App --wait | Out-Null
az provider register --namespace Microsoft.Sql --wait | Out-Null
az provider register --namespace Microsoft.OperationalInsights --wait | Out-Null
az provider register --namespace Microsoft.Insights --wait | Out-Null
az provider register --namespace Microsoft.CognitiveServices --wait | Out-Null

Write-Host "Creating resource group '$ResourceGroup' in '$Location'..."
az group create --name $ResourceGroup --location $Location --output none

Write-Host "Creating Azure Container Registry '$AcrName'..."
az acr create --resource-group $ResourceGroup --name $AcrName --sku Basic --admin-enabled false --output none

Write-Host "Building and pushing container image '$containerImage'..."
az acr build --registry $AcrName --image "claims-demo:$ImageTag" --file "$repoRoot/Dockerfile" "$repoRoot" --output none

if ($AgentRuntime -eq 'foundry') {
    Write-Host "Creating Azure AI Foundry account '$FoundryAccountName'..."
    az cognitiveservices account create `
        --name $FoundryAccountName `
        --resource-group $ResourceGroup `
        --location $Location `
        --kind AIServices `
        --sku S0 `
        --assign-identity `
        --output none

    az cognitiveservices account update `
        --name $FoundryAccountName `
        --resource-group $ResourceGroup `
        --custom-domain $FoundryAccountName `
        --output none

    Write-Host "Creating Foundry project '$FoundryProjectName'..."
    az cognitiveservices account project create `
        --name $FoundryAccountName `
        --project-name $FoundryProjectName `
        --resource-group $ResourceGroup `
        --location $Location `
        --display-name "$AppName Foundry" `
        --description "Claims demo observability project" `
        --output none

    Write-Host 'Creating GPT-4.1 model deployments...'
    az cognitiveservices account deployment create `
        --name $FoundryAccountName `
        --resource-group $ResourceGroup `
        --deployment-name $CoordinatorModel `
        --model-name $CoordinatorModel `
        --model-version 2025-04-14 `
        --model-format OpenAI `
        --sku-capacity 10 `
        --sku-name GlobalStandard `
        --output none

    az cognitiveservices account deployment create `
        --name $FoundryAccountName `
        --resource-group $ResourceGroup `
        --deployment-name $SpecialistModel `
        --model-name $SpecialistModel `
        --model-version 2025-04-14 `
        --model-format OpenAI `
        --sku-capacity 20 `
        --sku-name GlobalStandard `
        --output none

    $projectDetails = az cognitiveservices account project show --name $FoundryAccountName --project-name $FoundryProjectName --resource-group $ResourceGroup -o json | ConvertFrom-Json
    $FoundryProjectEndpoint = $projectDetails.properties.endpoints.'AI Foundry API'
}

$deploymentName = "claims-demo-deploy-$((Get-Date).ToString('yyyyMMddHHmmss'))"

$deploymentParameters = @(
    'location=' + $Location,
    'sqlLocation=' + $SqlLocation,
    'appName=' + $AppName,
    'containerImage=' + $containerImage,
    'agentRuntime=' + $AgentRuntime,
    'sqlAdminLogin=' + $SqlAdminLogin,
    'sqlAdminPassword=' + $SqlAdminPassword
)

if ($AgentRuntime -eq 'foundry') {
    $deploymentParameters += 'foundryProjectEndpoint=' + $FoundryProjectEndpoint
    $deploymentParameters += 'coordinatorModel=' + $CoordinatorModel
    $deploymentParameters += 'specialistModel=' + $SpecialistModel
}

Write-Host "Deploying Azure infrastructure with Bicep..."
$deploymentArgs = @(
    'deployment', 'group', 'create',
    '--name', $deploymentName,
    '--resource-group', $ResourceGroup,
    '--template-file', "$repoRoot/infra/main.bicep",
    '--parameters',
    "location=$Location",
    "sqlLocation=$SqlLocation",
    "appName=$AppName",
    "containerImage=$containerImage",
    "agentRuntime=$AgentRuntime",
    "sqlAdminLogin=$SqlAdminLogin",
    "sqlAdminPassword=$SqlAdminPassword"
)

if ($AgentRuntime -eq 'foundry') {
    $deploymentArgs += @(
        "foundryProjectEndpoint=$FoundryProjectEndpoint",
        "coordinatorModel=$CoordinatorModel",
        "specialistModel=$SpecialistModel"
    )
}

$deploymentArgs += @('--query', 'properties.outputs', '-o', 'json')

$deploymentOutput = & az @deploymentArgs | ConvertFrom-Json

$appUrl = $deploymentOutput.appUrl.value
$dbHost = $deploymentOutput.databaseHost.value
$identityClientId = $deploymentOutput.managedIdentityClientId.value
$identityPrincipalId = $deploymentOutput.managedIdentityPrincipalId.value
$acrResourceId = az acr show --name $AcrName --resource-group $ResourceGroup --query id -o tsv

if ([string]::IsNullOrWhiteSpace($identityPrincipalId)) {
    throw 'Deployment completed without returning a managed identity principal ID. Azure role assignments could not be created.'
}

if ($AgentRuntime -eq 'foundry') {
    $FoundryAccountResourceId = az cognitiveservices account show --name $FoundryAccountName --resource-group $ResourceGroup --query id -o tsv
    $FoundryProjectResourceId = az cognitiveservices account project show --name $FoundryAccountName --project-name $FoundryProjectName --resource-group $ResourceGroup --query id -o tsv

    Write-Host 'Granting the app managed identity permission to the Foundry resources...'
    az role assignment create --assignee-object-id $identityPrincipalId --assignee-principal-type ServicePrincipal --role "Cognitive Services OpenAI User" --scope $FoundryAccountResourceId --only-show-errors | Out-Null
    az role assignment create --assignee-object-id $identityPrincipalId --assignee-principal-type ServicePrincipal --role "Foundry User" --scope $FoundryProjectResourceId --only-show-errors | Out-Null
}

Write-Host 'Granting the app identity permission to pull the container image from ACR...'
az role assignment create --assignee-object-id $identityPrincipalId --assignee-principal-type ServicePrincipal --role AcrPull --scope $acrResourceId --only-show-errors | Out-Null

if (-not $SkipSeed) {
    if ([string]::IsNullOrWhiteSpace($dbHost)) {
        throw 'Deployment did not return an Azure SQL host. The database seed step was skipped because the host is missing.'
    }

    $databaseUrl = "mssql+pyodbc://${SqlAdminLogin}:${SqlAdminPassword}@${dbHost}:1433/${SqlDatabaseName}?driver={ODBC Driver 18 for SQL Server}&Encrypt=yes&TrustServerCertificate=no"

    Write-Host 'Seeding Azure SQL policy data and provisioning the app identity...'
    try {
        $env:DATABASE_URL = $databaseUrl
        $env:AZURE_SQL_APP_IDENTITY_NAME = "$AppName-id"
        $env:AZURE_SQL_APP_IDENTITY_CLIENT_ID = $identityClientId
        & "$repoRoot/.venv/Scripts/python.exe" "$repoRoot/scripts/seed_sql.py"
        if ($LASTEXITCODE -ne 0) {
            throw "Azure SQL bootstrap failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
        Remove-Item Env:AZURE_SQL_APP_IDENTITY_NAME -ErrorAction SilentlyContinue
        Remove-Item Env:AZURE_SQL_APP_IDENTITY_CLIENT_ID -ErrorAction SilentlyContinue
    }
}

Write-Host ''
Write-Host 'Deployment complete.'
Write-Host "App URL: $appUrl"
Write-Host "Human review queue: $appUrl/human-review"
Write-Host "Database host: $dbHost"
Write-Host "Managed identity client ID: $identityClientId"
Write-Host 'The repository never stores the password or Azure IDs. You are prompted at runtime only.'

if ($AgentRuntime -eq 'foundry') {
    Write-Host "Foundry endpoint: $FoundryProjectEndpoint"
    Write-Host 'If you need to run the app locally with this identity, set AZURE_CLIENT_ID to the managed identity client ID.'
}
