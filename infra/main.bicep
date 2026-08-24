@description('The Azure region for all resources except Azure SQL.')
param location string = resourceGroup().location

@description('The Azure region for the Azure SQL server and database. Default keeps SQL aligned with the rest of the app, but can be overridden for region constraints.')
param sqlLocation string = location

@description('The base name used for the app and Azure resources.')
param appName string = 'claims-demo-prod'

@description('The image reference for the deployed claims API container.')
param containerImage string = 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest'

@description('The Azure SQL administrator login name.')
param sqlAdminLogin string = 'claimsadmin'

@secure()
@description('The Azure SQL administrator password.')
param sqlAdminPassword string

@description('The runtime mode for the claims app. Use synthetic for local demos and foundry for Azure-hosted AI orchestration.')
param agentRuntime string = 'synthetic'

@description('The Foundry project endpoint used when AGENT_RUNTIME=foundry.')
param foundryProjectEndpoint string = ''

@description('The model deployment name for the coordinator model.')
param coordinatorModel string = 'gpt-4.1'

@description('The model deployment name for the specialist model.')
param specialistModel string = 'gpt-4.1-mini'

var logAnalyticsName = '${appName}-law'
var appInsightsName = '${appName}-appi'
var containerEnvName = '${appName}-aca-env'
var containerAppName = appName
var foundryAccountName = '${take(replace(appName, '-', ''), 24)}ai'
var foundryProjectName = 'claims-demo'
var sqlServerName = '${take(replace(appName, '-', ''), 20)}sql'
var sqlDatabaseName = 'claims_demo'
var databaseUrl = 'mssql+pyodbc://${sqlAdminLogin}:${sqlAdminPassword}@${sqlServer.properties.fullyQualifiedDomainName}:1433/${sqlDatabaseName}?driver={ODBC Driver 18 for SQL Server}&Encrypt=yes&TrustServerCertificate=no'

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: logAnalyticsName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    features: {
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: appInsightsName
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
    Flow_Type: 'Bluefield'
    Request_Source: 'rest'
  }
}

resource managedIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${appName}-id'
  location: location
}

resource containerAppEnvironment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: containerEnvName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
  }
}

resource foundryAccount 'Microsoft.CognitiveServices/accounts@2024-10-01' = if (agentRuntime == 'foundry') {
  name: foundryAccountName
  location: location
  kind: 'AIServices'
  sku: {
    name: 'S0'
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    customSubDomainName: foundryAccountName
    publicNetworkAccess: 'Enabled'
  }
}

resource foundryProject 'Microsoft.CognitiveServices/accounts/projects@2024-10-01' = if (agentRuntime == 'foundry') {
  parent: foundryAccount
  name: foundryProjectName
  location: location
  properties: {
    description: 'Claims demo observability project'
  }
}

resource sqlServer 'Microsoft.Sql/servers@2023-08-01-preview' = {
  name: sqlServerName
  location: sqlLocation
  properties: {
    administratorLogin: sqlAdminLogin
    administratorLoginPassword: sqlAdminPassword
    version: '12.0'
    publicNetworkAccess: 'Enabled'
    minimalTlsVersion: '1.2'
  }
}

resource sqlDatabase 'Microsoft.Sql/servers/databases@2023-08-01-preview' = {
  parent: sqlServer
  name: sqlDatabaseName
  location: sqlLocation
  sku: {
    name: 'Basic'
    tier: 'Basic'
    capacity: 5
  }
  properties: {
    collation: 'SQL_Latin1_General_CP1_CI_AS'
    maxSizeBytes: 2147483648
    zoneRedundant: false
    readScale: 'Disabled'
    requestedBackupStorageRedundancy: 'Local'
  }
}

resource sqlAllowAzure 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = {
  parent: sqlServer
  name: 'AllowAzureServices'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource containerApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: containerAppName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${managedIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: containerAppEnvironment.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
        allowInsecure: false
        transport: 'auto'
      }
      registries: [
        {
          server: split(containerImage, '/')[0]
          identity: managedIdentity.id
        }
      ]
      secrets: [
        {
          name: 'database-url'
          value: databaseUrl
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'claims-demo'
          image: containerImage
          env: [
            {
              name: 'PORT'
              value: '8000'
            }
            {
              name: 'AGENT_RUNTIME'
              value: agentRuntime
            }
            {
              name: 'DATABASE_URL'
              secretRef: 'database-url'
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              value: appInsights.properties.ConnectionString
            }
            {
              name: 'FOUNDRY_PROJECT_ENDPOINT'
              value: foundryProjectEndpoint
            }
            {
              name: 'FOUNDRY_COORDINATOR_MODEL'
              value: coordinatorModel
            }
            {
              name: 'FOUNDRY_SPECIALIST_MODEL'
              value: specialistModel
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: managedIdentity.properties.clientId
            }
            {
              name: 'AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING'
              value: 'true'
            }
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              initialDelaySeconds: 30
              periodSeconds: 30
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8000
              }
              initialDelaySeconds: 15
              periodSeconds: 15
            }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 2
      }
    }
  }
}

output appUrl string = 'https://${containerApp.properties.configuration.ingress.fqdn}'
output databaseHost string = sqlServer.properties.fullyQualifiedDomainName
output foundryProjectEndpoint string = agentRuntime == 'foundry' ? foundryProject.properties.endpoints['AI Foundry API'] : ''
output applicationInsightsConnectionString string = appInsights.properties.ConnectionString
output managedIdentityClientId string = managedIdentity.properties.clientId
output managedIdentityPrincipalId string = managedIdentity.properties.principalId
output managedIdentityResourceId string = managedIdentity.id
