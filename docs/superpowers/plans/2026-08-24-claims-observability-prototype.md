# Claims Observability Prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and deploy a safe synthetic claims-triage demonstration that exposes Foundry agent behavior through OpenTelemetry, Azure Monitor, and Application Insights.

**Architecture:** A FastAPI API receives synthetic claims and coordinates a Foundry-native routing agent with fraud and settlement specialist agents. The service emits redacted OpenTelemetry spans and metrics to Azure Monitor; a bounded local CLI submits only generated synthetic claims to an explicit allowlist of targets.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, pytest, Microsoft Agent Framework, Azure Identity, Azure Monitor OpenTelemetry, Azure Container Apps, Azure Container Registry, Bicep.

## Global Constraints

- Use only synthetic data; do not log claim descriptions, prompt content, completions, identifiers, secrets, or connection strings.
- Use `DefaultAzureCredential` and a user-assigned managed identity; do not use Foundry API keys.
- Reject unsafe load-test targets; default to dry-run and cap execution at 500 requests and concurrency 10.
- Never create Azure resources or deploy without an approved command batch pinned to the intended subscription and tenant.

---

### Task 1: Create the safe domain contracts

**Files:**
- Create: `pyproject.toml`
- Create: `src/claims_demo/models.py`
- Create: `tests/test_models.py`

**Interfaces:**
- Produces: `Claim`, `TriageDecision`, and `DecisionRoute` Pydantic types used by the API, agents, and load generator.

- [ ] **Step 1: Write the failing contract tests**

```python
def test_high_value_claim_requires_human_review() -> None:
    claim = Claim(
        claim_id="demo-001",
        estimate_gbp=15001,
        description="Synthetic test only",
        notified_after_days=0,
        prior_claims_12m=0,
    )
    assert determine_settlement_route(claim) is DecisionRoute.HUMAN_REVIEW
```

- [ ] **Step 2: Run the contract test**

Run: `python -m pytest tests/test_models.py -v`
Expected: FAIL because the package and contract symbols do not yet exist.

- [ ] **Step 3: Implement the minimal contracts**

```python
class DecisionRoute(StrEnum):
    SETTLEMENT = "settlement"
    FRAUD_REVIEW = "fraud_review"
    HUMAN_REVIEW = "human_review"


def determine_settlement_route(claim: Claim) -> DecisionRoute:
    return DecisionRoute.HUMAN_REVIEW if claim.estimate_gbp > 15_000 else DecisionRoute.SETTLEMENT
```

- [ ] **Step 4: Run the contract test again**

Run: `python -m pytest tests/test_models.py -v`
Expected: PASS.

### Task 2: Implement redacted behavior telemetry

**Files:**
- Create: `src/claims_demo/telemetry.py`
- Create: `tests/test_telemetry.py`

**Interfaces:**
- Consumes: `Claim`, `TriageDecision`.
- Produces: `configure_telemetry()`, `triage_span()`, and `record_decision()`; callers supply only allowlisted attributes.

- [ ] **Step 1: Write failing telemetry tests**

```python
def test_claim_description_is_not_added_to_span_attributes() -> None:
    attributes = behavior_attributes(
        claim_id="demo-001",
        agent_name="fraud_agent",
        route="fraud_review",
        claim_description="Must not be exported",
    )
    assert "claim.description" not in attributes
    assert attributes["agent.name"] == "fraud_agent"
```

- [ ] **Step 2: Run the telemetry test**

Run: `python -m pytest tests/test_telemetry.py -v`
Expected: FAIL because telemetry helpers do not yet exist.

- [ ] **Step 3: Implement allowlisted telemetry**

```python
SAFE_ATTRIBUTE_KEYS = {"agent.name", "agent.role", "decision.route", "claim.id"}


def behavior_attributes(*, claim_id: str, agent_name: str, route: str, **_: object) -> dict[str, str]:
    return {
        "claim.id": claim_id,
        "agent.name": agent_name,
        "decision.route": route,
    }
```

- [ ] **Step 4: Run the telemetry test again**

Run: `python -m pytest tests/test_telemetry.py -v`
Expected: PASS.

### Task 3: Build deterministic synthetic agent adapters and Foundry client boundary

**Files:**
- Create: `src/claims_demo/agents.py`
- Create: `tests/test_agents.py`

**Interfaces:**
- Consumes: `Claim`.
- Produces: `TriageService.triage(claim: Claim) -> TriageDecision`.
- Depends on: an injected `AgentRuntime` protocol; production implementation uses Foundry-native agents and `DefaultAzureCredential`, while tests use the deterministic synthetic runtime.

- [ ] **Step 1: Write a failing multi-agent orchestration test**

```python
def test_late_claim_routes_to_fraud_then_human_review() -> None:
    decision = TriageService(SyntheticAgentRuntime()).triage(
        Claim("demo-002", 3_000, "Synthetic", 15, 2)
    )
    assert decision.route is DecisionRoute.HUMAN_REVIEW
    assert decision.agent_path == ["triage", "fraud_agent"]
```

- [ ] **Step 2: Run the agent test**

Run: `python -m pytest tests/test_agents.py -v`
Expected: FAIL because `TriageService` is unavailable.

- [ ] **Step 3: Implement minimal deterministic agent orchestration and spans**

```python
class TriageService:
    def triage(self, claim: Claim) -> TriageDecision:
        with triage_span("triage", "coordinator", claim.claim_id):
            if self._runtime.fraud_score(claim) >= 0.6:
                with triage_span("fraud_agent", "specialist", claim.claim_id):
                    return TriageDecision.human_review(["triage", "fraud_agent"])
            return self._runtime.settle(claim)
```

- [ ] **Step 4: Run the agent test again**

Run: `python -m pytest tests/test_agents.py -v`
Expected: PASS.

### Task 4: Expose the API and health endpoints

**Files:**
- Create: `src/claims_demo/api.py`
- Create: `tests/test_api.py`

**Interfaces:**
- Consumes: `POST /triage` JSON `Claim`.
- Produces: JSON `TriageDecision`, `GET /healthz` 200, and OpenTelemetry request correlation.

- [ ] **Step 1: Write failing API tests**

```python
def test_triage_endpoint_returns_a_human_review_decision(client: TestClient) -> None:
    response = client.post("/triage", json=HIGH_RISK_CLAIM)
    assert response.status_code == 200
    assert response.json()["route"] == "human_review"
```

- [ ] **Step 2: Run the API test**

Run: `python -m pytest tests/test_api.py -v`
Expected: FAIL because the FastAPI application does not exist.

- [ ] **Step 3: Implement the minimal FastAPI application**

```python
app = FastAPI()


@app.post("/triage", response_model=TriageDecision)
def triage(claim: Claim) -> TriageDecision:
    return TriageService.from_environment().triage(claim)
```

- [ ] **Step 4: Run API tests again**

Run: `python -m pytest tests/test_api.py -v`
Expected: PASS.

### Task 5: Add the bounded synthetic load generator

**Files:**
- Create: `src/claims_demo/loadtest.py`
- Create: `tests/test_loadtest.py`

**Interfaces:**
- Consumes: CLI arguments `--base-url`, `--requests`, `--concurrency`, `--scenario`, `--execute`.
- Produces: a JSON run summary containing run ID, request counts, routes, error counts, and latency percentiles.

- [ ] **Step 1: Write failing load-safety tests**

```python
def test_load_test_rejects_unallowlisted_url() -> None:
    with pytest.raises(ValueError, match="allowlisted"):
        validate_target("https://example.com/triage")
```

- [ ] **Step 2: Run the load-safety test**

Run: `python -m pytest tests/test_loadtest.py -v`
Expected: FAIL because `validate_target` does not exist.

- [ ] **Step 3: Implement target validation and bounded execution**

```python
MAX_REQUESTS = 500
MAX_CONCURRENCY = 10
DEFAULT_ALLOWED_HOSTS = {"localhost", "127.0.0.1"}


def validate_target(url: str, allowed_hosts: set[str] = DEFAULT_ALLOWED_HOSTS) -> None:
    if urlparse(url).hostname not in allowed_hosts:
        raise ValueError("Load-test target is not allowlisted")
```

- [ ] **Step 4: Run load-generator tests again**

Run: `python -m pytest tests/test_loadtest.py -v`
Expected: PASS.

### Task 6: Package and document the service

**Files:**
- Create: `Dockerfile`
- Create: `.dockerignore`
- Create: `README.md`
- Create: `infra/main.bicep`
- Create: `infra/main.parameters.json`
- Create: `infra/queries.kql`

**Interfaces:**
- Produces: an ACR-buildable image, Bicep infrastructure definition, and Kusto queries for agent route, latency, error, and escalation dashboards.

- [ ] **Step 1: Write the deployment validation scripts**

```powershell
python -m pytest -q
python -m compileall src
az bicep build --file infra/main.bicep
```

- [ ] **Step 2: Add the Dockerfile and Bicep template**

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .
CMD ["uvicorn", "claims_demo.api:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 3: Run local packaging checks**

Run: `python -m pytest -q; python -m compileall src; az bicep build --file infra/main.bicep`
Expected: all commands exit 0.

- [ ] **Step 4: Request approval for Azure provisioning**

Present the exact subscription- and tenant-pinned command batch before creating the resource group, Foundry resource, deployments, Log Analytics/Application Insights, ACR, identity, Container Apps environment, Container App, and role assignments.
