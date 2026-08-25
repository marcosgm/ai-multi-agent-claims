# SQL Agent Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Azure SQL a mandatory, managed-identity-authenticated, explicitly traced dependency beneath every specialist-agent path while preserving zero-setup local memory mode.

**Architecture:** `ClaimStore` remains the SQL boundary and emits stable client spans. A new deterministic `PolicyLookupTool` is injected into synthetic and Foundry triage services, where it runs inside the selected specialist span. Deployment owns schema, policy seeding, and contained-user grants; runtime startup verifies rather than mutates schema.

**Tech Stack:** Python 3.11, FastAPI, Microsoft Agent Framework, Azure Identity, Azure Monitor OpenTelemetry, pyodbc, Azure SQL, Bicep, PowerShell, KQL, pytest

## Global Constraints

- Configured Azure SQL must fail fast; it must never activate an in-memory fallback.
- Missing Azure SQL configuration intentionally selects memory mode for local development.
- Runtime SQL authentication must use the existing user-assigned managed identity.
- Models never generate SQL or decide whether policy lookup runs.
- SQL spans must not contain hostnames, connection strings, tokens, raw SQL, claim descriptions, or policy descriptions.
- Runtime identity receives only `db_datareader` and `db_datawriter`.
- No ORM, pool, migration framework, new database engine, or expanded human-review workflow.

---

### Task 1: Database Telemetry Primitive

**Files:**
- Modify: `src/claims_demo/telemetry.py`
- Modify: `tests/test_telemetry.py`

**Interfaces:**
- Produces: `database_span(operation: str, collection: str, *, claim_id: str | None = None) -> ContextManager[Span]`
- Produces stable `SpanKind.CLIENT` spans named `db.<operation-lower> <collection>`.

- [x] **Step 1: Write failing telemetry tests**

Add tests using an in-memory OpenTelemetry exporter that call:

```python
with database_span("SELECT", "insurance_policies", claim_id="claim-001"):
    pass
```

Assert the span name is `db.query insurance_policies`, kind is `SpanKind.CLIENT`, and attributes include:

```python
{
    "db.system.name": "microsoft.sql_server",
    "db.namespace": "claims_demo",
    "db.operation.name": "SELECT",
    "db.collection.name": "insurance_policies",
    "server.port": 1433,
    "claim.id": "claim-001",
}
```

Add a second test that raises `RuntimeError("query failed")` inside the context and asserts error status plus one recorded exception event.

- [x] **Step 2: Run tests and verify RED**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_telemetry.py -q
```

Expected: import failure because `database_span` does not exist.

- [x] **Step 3: Implement the telemetry helper**

Map operations to stable names:

```python
_DATABASE_SPAN_ACTIONS = {
    "SELECT": "query",
    "MERGE": "write",
    "INSERT": "write",
    "HEALTH": "health",
}
```

Start the span with `kind=trace.SpanKind.CLIENT`. In `except Exception as exc`, call `span.record_exception(exc)`, set `Status(StatusCode.ERROR)`, and re-raise. Do not accept host, SQL text, or arbitrary attributes.

- [x] **Step 4: Run tests and verify GREEN**

Run the focused telemetry tests, then `tests/test_telemetry.py tests/test_store.py`.

- [x] **Step 5: Commit**

```powershell
git add src/claims_demo/telemetry.py tests/test_telemetry.py
git commit -m "Add Azure SQL dependency spans"
```

---

### Task 2: Fail-Fast Managed-Identity Claim Store

**Files:**
- Modify: `src/claims_demo/store.py`
- Modify: `tests/test_store.py`

**Interfaces:**
- `ClaimStore.from_environment()` reads `AZURE_SQL_SERVER`, `AZURE_SQL_DATABASE`, and `AZURE_CLIENT_ID`.
- `ClaimStore.backend_status() -> dict[str, str]` returns only kind/status.
- SQL connections acquire `https://database.windows.net/.default` tokens and pass ODBC attribute `1256`.
- Existing `get_policy_matches`, `list_human_review_queue`, and `record_claim_result` signatures remain stable.

- [x] **Step 1: Write failing configuration and connection tests**

Add tests proving:

```python
assert ClaimStore(sql_server=None, sql_database=None).database_kind == "memory"

with pytest.raises(ValueError, match="AZURE_SQL_SERVER and AZURE_SQL_DATABASE"):
    ClaimStore(sql_server="demo.database.windows.net", sql_database=None)
```

Monkeypatch `DefaultAzureCredential` and `pyodbc.connect`; assert the credential receives `managed_identity_client_id`, token scope is `https://database.windows.net/.default`, and `attrs_before` contains integer key `1256` with a packed UTF-16LE token.

- [x] **Step 2: Run focused tests and verify RED**

Run `tests/test_store.py`; expected failures are constructor/signature mismatches and missing token authentication.

- [x] **Step 3: Implement explicit store modes and token connection**

Replace URL detection and parsing with explicit server/database configuration. Keep `InMemoryClaimStore` only when both settings are absent. Construct:

```text
Driver={ODBC Driver 18 for SQL Server};
Server=tcp:<server>,1433;
Database=<database>;
Encrypt=yes;
TrustServerCertificate=no;
Connection Timeout=30
```

Pack the access token with:

```python
token_bytes = token.token.encode("utf-16-le")
token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
```

- [x] **Step 4: Write failing no-fallback and schema-check tests**

Use fake connection/cursor objects to prove configured SQL exceptions from `initialize`, `get_policy_matches`, `list_human_review_queue`, and `record_claim_result` propagate and leave the backend as SQL. Assert `initialize()` checks all three required `OBJECT_ID` values but executes no `CREATE TABLE`.

- [x] **Step 5: Implement fail-fast operations with database spans**

Delete all `except Exception` fallback assignments. Wrap health, policy query, claim merge, queue insert, and queue read operations in `database_span`. Retain parameterized SQL. `backend_status()` returns `memory/ready` or `sqlserver/connected` only after successful initialization.

- [x] **Step 6: Run focused tests and verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_store.py tests/test_telemetry.py -q
```

- [x] **Step 7: Commit**

```powershell
git add src/claims_demo/store.py tests/test_store.py
git commit -m "Use fail-fast managed identity SQL store"
```

---

### Task 3: Deterministic Policy Lookup Tool

**Files:**
- Create: `src/claims_demo/policy_tool.py`
- Create: `tests/test_policy_tool.py`
- Modify: `src/claims_demo/agents.py`
- Modify: `src/claims_demo/foundry.py`
- Modify: `tests/test_agents.py`
- Modify: `tests/test_foundry.py`

**Interfaces:**
- Produces `PolicyLookup` protocol and `PolicyLookupTool(store: ClaimStore | InMemoryClaimStore)`.
- Produces `lookup(claim: Claim, *, agent_name: str) -> list[dict[str, Any]]`.
- Both triage service constructors require a `PolicyLookup`.

- [ ] **Step 1: Write failing policy tool tests**

Use a recording fake store. Call:

```python
records = PolicyLookupTool(store).lookup(claim, agent_name="settlement_agent")
```

Assert one call with `claim.estimate_gbp`, records are returned unchanged, and a `tool.policy_lookup` span includes claim ID, agent name, tool name, and match count.

- [ ] **Step 2: Run tool tests and verify RED**

Expected: `claims_demo.policy_tool` import failure.

- [ ] **Step 3: Implement the policy tool**

Create a narrow protocol, deterministic wrapper, and `format_policy_context(records) -> str` that includes only code, limit, deductible, and type. Do not include descriptions.

- [ ] **Step 4: Write failing synthetic and Foundry integration tests**

For both fraud and settlement routes, inject a recording policy lookup and assert:

```python
assert lookup.calls == [(claim.claim_id, expected_specialist)]
```

For Foundry, record specialist messages and assert they contain `Policy context:` plus the expected policy code. Assert coordinator messages do not contain policy context.

- [ ] **Step 5: Integrate the tool inside specialist spans**

Update `TriageService` and `FoundryTriageService` constructors. After routing and inside the selected specialist `triage_span`, call lookup exactly once. Append formatted context to the Foundry specialist message. Keep coordinator routing input unchanged.

- [ ] **Step 6: Run agent-focused tests and verify GREEN**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_policy_tool.py tests/test_agents.py tests/test_foundry.py -q
```

- [ ] **Step 7: Commit**

```powershell
git add src/claims_demo/policy_tool.py src/claims_demo/agents.py src/claims_demo/foundry.py tests/test_policy_tool.py tests/test_agents.py tests/test_foundry.py
git commit -m "Add specialist policy lookup tool"
```

---

### Task 4: API Composition And Database Health

**Files:**
- Modify: `src/claims_demo/api.py`
- Modify: `tests/test_api.py`

**Interfaces:**
- `create_triage_service(policy_lookup: PolicyLookup) -> Any`
- `/healthz` returns `{"status": "ok", "database": {"kind": ..., "status": ...}}`.

- [ ] **Step 1: Write failing API tests**

Assert local health returns memory/ready and contains no server/database/client-ID keys. Add a composition test proving the global store-backed policy tool is passed to synthetic and Foundry service factories.

- [ ] **Step 2: Run API tests and verify RED**

Expected: old flat health response and missing service parameter.

- [ ] **Step 3: Wire one store and one tool into both runtimes**

Construct the store first, initialize it, construct `PolicyLookupTool(_store)`, then create the selected triage service with that tool. Return `_store.backend_status()` from health.

- [ ] **Step 4: Run focused and full tests**

Run `tests/test_api.py`, then the full `pytest -q` suite.

- [ ] **Step 5: Commit**

```powershell
git add src/claims_demo/api.py tests/test_api.py
git commit -m "Expose database health and wire policy tool"
```

---

### Task 5: Passwordless Azure SQL Deployment

**Files:**
- Modify: `scripts/seed_sql.py`
- Modify: `scripts/Deploy-Azure.ps1`
- Modify: `infra/main.bicep`
- Modify: `Dockerfile`
- Modify: `tests/test_infrastructure.py`
- Create: `tests/test_seed_sql.py`

**Interfaces:**
- Seed script accepts `DATABASE_URL` only for bootstrap plus `AZURE_SQL_APP_IDENTITY_NAME` and `AZURE_SQL_APP_IDENTITY_CLIENT_ID`.
- Runtime receives `AZURE_SQL_SERVER`, `AZURE_SQL_DATABASE`, and `AZURE_CLIENT_ID`.
- Runtime has no `DATABASE_URL` secret.

- [ ] **Step 1: Write failing seed and infrastructure tests**

Test client-ID conversion with a fixed GUID and assert idempotent principal SQL uses:

```sql
CREATE USER [identity] WITH SID = 0x..., TYPE = E
ALTER ROLE db_datareader ADD MEMBER [identity]
ALTER ROLE db_datawriter ADD MEMBER [identity]
```

Assert Bicep has no `database-url` secret or runtime `DATABASE_URL`, and has both non-secret SQL settings. Assert the Dockerfile contains Microsoft package repository setup, `ACCEPT_EULA=Y`, `msodbcsql18`, and `odbcinst -q -d` validation.

- [ ] **Step 2: Run infrastructure tests and verify RED**

Run `tests/test_seed_sql.py tests/test_infrastructure.py`; expected failures cover all new requirements.

- [ ] **Step 3: Implement idempotent identity bootstrap**

Validate the identity name as a safe SQL identifier and parse the client ID with `uuid.UUID`. Generate the binary SID, check `sys.database_principals`, create only when missing, and idempotently add read/write roles. Keep schema creation and policy upserts in the same committed bootstrap transaction.

- [ ] **Step 4: Update Bicep and deployment script**

Remove `databaseUrl`, Container Apps database secret, and `DATABASE_URL`. Add runtime server/database values. Before invoking `seed_sql.py`, set both identity bootstrap variables from deployment outputs. Clear password and bootstrap environment variables in a `finally` block.

- [ ] **Step 5: Install and validate ODBC Driver 18**

Add Microsoft's Debian package source and signing key using the image's Debian version, install `msodbcsql18` and `unixodbc`, and run `odbcinst -q -d` during build.

- [ ] **Step 6: Run tests and static infrastructure validation**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_seed_sql.py tests/test_infrastructure.py -q
az bicep build --file infra/main.bicep
docker build -t claims-demo:0.4.0 .
```

- [ ] **Step 7: Commit**

```powershell
git add scripts/seed_sql.py scripts/Deploy-Azure.ps1 infra/main.bicep Dockerfile tests/test_seed_sql.py tests/test_infrastructure.py
git commit -m "Use passwordless Azure SQL at runtime"
```

---

### Task 6: Demo Queries And Operator Documentation

**Files:**
- Modify: `infra/queries.kql`
- Modify: `README.md`
- Modify: `INSTALLATION.md`
- Modify: `docs/production/azure-prod-deployment-notes.md`
- Modify: `tests/test_infrastructure.py`

**Interfaces:**
- KQL references stable names from Tasks 1 and 3.
- Documentation describes memory mode, managed-identity SQL mode, expected trace tree, and failure behavior.

- [ ] **Step 1: Add failing KQL contract assertions**

Require `tool.policy_lookup`, `db.query insurance_policies`, `db.write claims`, `db.write human_review_queue`, `operation_Id`, and `success` in `infra/queries.kql`.

- [ ] **Step 2: Run infrastructure tests and verify RED**

Expected: missing KQL dependency names.

- [ ] **Step 3: Add operator-ready KQL and documentation**

Add queries for end-to-end operation inspection, SQL success/failure counts, failed SQL dependencies, and specialist lookup comparison. Update setup guidance to remove runtime password URLs and document managed-identity grants, startup failure, local memory mode, health output, and post-deploy trace verification.

- [ ] **Step 4: Run complete verification**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
az bicep build --file infra/main.bicep
docker build -t claims-demo:0.4.0 .
git diff --check
```

- [ ] **Step 5: Commit**

```powershell
git add infra/queries.kql README.md INSTALLATION.md docs/production/azure-prod-deployment-notes.md tests/test_infrastructure.py
git commit -m "Document SQL observability demo"
```

---

### Task 7: Azure Demo Verification

**Files:**
- No source changes expected unless validation reveals a defect.

**Interfaces:**
- Consumes the deployment script and KQL from previous tasks.
- Produces a verified Container Apps revision and Application Insights evidence.

- [ ] **Step 1: Deploy image `0.4.0` with the production helper**

Use execution-time credentials only. Confirm the seed step provisions schema, policy data, and the contained managed-identity user.

- [ ] **Step 2: Verify health and durable workflows**

Assert `/healthz` reports `sqlserver/connected`. Submit unique low-risk and fraud-review claim IDs, confirm successful responses, and confirm the fraud claim appears in `/human-review`.

- [ ] **Step 3: Verify Application Insights traces**

Run the committed KQL against both operation IDs. Confirm coordinator, selected specialist, `tool.policy_lookup`, `db.query insurance_policies`, and `db.write claims`; confirm `db.write human_review_queue` on the fraud operation.

- [ ] **Step 4: Verify restart durability**

Restart or replace the active revision without reseeding, then verify the review record remains available and a repeated claim ID updates rather than duplicates.

- [ ] **Step 5: Record final evidence**

Report revision, image, health result, test claim IDs, operation IDs, dependency names, success values, and any Application Insights ingestion delay. Do not record credentials, tokens, hostnames, or connection strings.