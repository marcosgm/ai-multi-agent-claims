# SQL Agent Observability Design

## Goal

Make Azure SQL a required, visible dependency of the production claims demo. Every specialist-agent path performs a deterministic policy lookup, every claim result remains durably persisted, and Application Insights shows correlated HTTP, agent, tool, and SQL spans.

## Success Criteria

- A settlement request produces a correlated `agent.settlement_agent -> tool.policy_lookup -> db.query insurance_policies` trace.
- A fraud request produces the same lookup beneath `agent.fraud_agent`.
- Completed claims produce `db.write claims`; human-review decisions also produce `db.write human_review_queue`.
- Azure SQL failures are never silently replaced by process-local state when SQL is configured.
- Container Apps authenticates to Azure SQL with its existing user-assigned managed identity.
- `/healthz` identifies the active database backend without exposing a server name, database name, identity, connection string, or credential.
- The container includes Microsoft ODBC Driver 18 for SQL Server.
- Deployment seeds the schema and policies, provisions the managed identity as a contained database user, and verifies SQL connectivity.
- Repository tests cover runtime behavior, telemetry contracts, infrastructure wiring, and failure semantics.

## Non-Goals

- Letting a language model generate or execute SQL.
- Letting a model decide whether to call the policy tool.
- Adding an ORM, connection pool, migration framework, or additional database engine.
- Exposing real customer or credential data in telemetry.
- Building a human-review workflow beyond the existing table.

## Architecture

### Store Boundary

`ClaimStore` remains the only component that executes SQL. Its operating mode is explicit:

- If `AZURE_SQL_SERVER` and `AZURE_SQL_DATABASE` are absent, it uses `InMemoryClaimStore` for local development and tests.
- If either Azure SQL setting is supplied, both are required and SQL is mandatory.
- Configured SQL connection, schema, query, and write failures propagate to the caller. They never install or activate an in-memory fallback.

The runtime SQL connection uses `DefaultAzureCredential(managed_identity_client_id=AZURE_CLIENT_ID)` and requests `https://database.windows.net/.default`. The token is packed for ODBC attribute `SQL_COPT_SS_ACCESS_TOKEN = 1256`. The ODBC connection string contains only Driver 18, server, database, encryption, and certificate-validation settings.

`ClaimStore.initialize()` performs a connectivity check and verifies that `dbo.insurance_policies`, `dbo.claims`, and `dbo.human_review_queue` exist. It does not create schema at runtime. The deployment seed script owns DDL and policy upserts.

### Policy Tool Boundary

Add a `PolicyLookup` protocol with this interface:

```python
class PolicyLookup(Protocol):
    def lookup(self, claim: Claim, *, agent_name: str) -> list[dict[str, Any]]: ...
```

`PolicyLookupTool` delegates to `ClaimStore.get_policy_matches(claim.estimate_gbp)`. It creates a `tool.policy_lookup` span with `claim.id`, `agent.name`, and `tool.name=policy_lookup`. It returns structured policy records; it never accepts SQL text.

Both `TriageService` and `FoundryTriageService` receive the tool by dependency injection. After coordinator routing, the selected specialist invokes the tool exactly once inside its specialist span. This is deterministic application orchestration rather than a model-selected function call, so every demo request yields the intended dependency path.

The specialist receives a compact policy summary containing policy code, coverage limit, deductible, and coverage type. Foundry prompts instruct the specialist to use the supplied policy context and never claim that payment was approved. The final `TriageDecision.reason` states that policy context was evaluated without exposing full policy descriptions.

### Request Flow

```text
POST /triage or POST /demo
|- agent.triage
|  `- agent.fraud_agent or agent.settlement_agent
|     `- tool.policy_lookup
|        `- db.query insurance_policies
`- db.write claims
   `- db.write human_review_queue (human-review route only)
```

The claim writes remain children of the incoming HTTP request. They do not need to be children of the specialist span because they occur after the triage decision is complete.

## Telemetry Contract

Database operations use explicit OpenTelemetry client spans so the demo does not depend on undocumented `pyodbc` auto-instrumentation behavior.

Span names are low-cardinality and stable:

- `db.health azure_sql`
- `db.query insurance_policies`
- `db.write claims`
- `db.write human_review_queue`

Database spans use `SpanKind.CLIENT` and these attributes:

- `db.system.name=microsoft.sql_server`
- `db.namespace=claims_demo`
- `db.operation.name=SELECT`, `MERGE`, or `INSERT`
- `db.collection.name=insurance_policies`, `claims`, or `human_review_queue`
- `server.port=1433`
- `claim.id` only for claim-specific operations

Do not record connection strings, access tokens, SQL administrator names, server hostnames, claim descriptions, raw SQL statements, or policy descriptions. On failure, spans record the exception, set error status, and re-raise.

`tool.policy_lookup` records only claim ID, selected agent, tool name, and match count. Existing agent allowlisted attributes remain unchanged.

Update `infra/queries.kql` with queries that:

- show end-to-end operations containing agent, tool, and SQL dependencies;
- count SQL calls by stable dependency name and success;
- find failed SQL dependencies and their parent operation;
- compare fraud and settlement specialist policy lookups.

## Health And Failure Semantics

Application startup constructs the selected store and calls `initialize()` before serving requests. A configured SQL backend that cannot authenticate, connect, or find required tables raises and terminates startup.

`GET /healthz` returns:

```json
{
  "status": "ok",
  "database": {
    "kind": "sqlserver",
    "status": "connected"
  }
}
```

Local memory mode reports `kind=memory` and `status=ready`. The endpoint does not run a database query on every probe; successful startup establishes readiness. SQL operation failures during requests propagate as server errors and appear as failed spans rather than switching backend.

## Azure Deployment

### Runtime Configuration

Remove the runtime `DATABASE_URL` secret. Container Apps receives only:

- `AZURE_SQL_SERVER`
- `AZURE_SQL_DATABASE=claims_demo`
- existing `AZURE_CLIENT_ID`

The SQL administrator password remains a secure Bicep/deployment parameter used to create the logical server and run bootstrap operations. It is never placed in Container Apps configuration.

### Managed Identity Database User

The deployment output already provides the user-assigned identity client ID. The seed script accepts the identity name and client ID and provisions an idempotent contained principal:

```sql
CREATE USER [claims-demo-prod-id] WITH SID = <16-byte-client-id>, TYPE = E;
ALTER ROLE db_datareader ADD MEMBER [claims-demo-prod-id];
ALTER ROLE db_datawriter ADD MEMBER [claims-demo-prod-id];
```

The bootstrap code converts the managed-identity client ID to the binary SID expected by Azure SQL. Supplying the SID and `TYPE = E` avoids a Microsoft Graph lookup. The identity does not receive `db_ddladmin` or `db_owner`.

The seed step is mandatory for production deployment. `-SkipSeed` remains useful only when an operator has independently provisioned and verified the same schema, policies, and identity grants; the script prints that responsibility clearly.

### Container Image

The Debian-based image installs Microsoft's package-signing key and repository, accepts the ODBC license noninteractively, and installs `msodbcsql18`. Build validation must confirm the driver registration with `odbcinst -q -d`.

## Testing

### Unit Tests

- Memory mode remains available only when Azure SQL settings are absent.
- Partial Azure SQL configuration is rejected.
- Configured SQL initialization and operation failures propagate without fallback.
- Managed-identity token bytes and ODBC attributes are passed to `pyodbc.connect`.
- Store methods emit stable client spans and mark failures as errors.
- `PolicyLookupTool` delegates the claim estimate, returns records, and emits its tool span.
- Synthetic and Foundry settlement paths invoke policy lookup exactly once.
- Synthetic and Foundry fraud paths invoke policy lookup exactly once.
- Foundry specialist input includes the compact policy context.
- `/healthz` reports memory or SQL status without sensitive values.

### Infrastructure Tests

- Bicep exposes non-secret Azure SQL server/database environment variables and does not create a runtime database URL secret.
- The deployment script passes identity name/client ID to the seed step.
- The Dockerfile installs Microsoft ODBC Driver 18.
- KQL contains the stable tool and database dependency names.

### Validation

Run the complete test suite, build the Bicep template, and build the container image. After deployment:

1. Verify `/healthz` reports `sqlserver/connected`.
2. Submit one low-risk claim and one fraud-review claim.
3. Verify both responses succeed and the human-review row appears.
4. Query Application Insights for both operation IDs.
5. Confirm each operation contains the expected coordinator, specialist, tool, query, and write spans.
6. Restart the active revision and confirm claims and the review queue remain durable.

## Security And Privacy

- Runtime database authentication is passwordless.
- Bootstrap credentials are execution-time inputs and are not committed, logged, or copied into application settings.
- SQL parameters remain parameterized.
- Telemetry uses stable operation summaries and excludes SQL text, hostnames, tokens, credentials, and free-text claim/policy descriptions.
- The managed identity receives only read/write data roles.