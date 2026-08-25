# Demo UI Module Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extract demo-page scenarios and HTML rendering from `claims_demo.api` into a focused, directly tested `claims_demo.demo_ui` module without changing `/demo` behavior.

**Architecture:** `claims_demo.demo_ui` will be a pure presentation module that owns scenario lookup and complete page rendering. `claims_demo.api` will retain FastAPI routes, claim construction, triage execution, and persistence, delegating only final rendering to `render_demo_page`.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic domain models, standard-library `html` and `json`, pytest, FastAPI TestClient

## Global Constraints

- Preserve the existing `/demo` GET and POST URLs and form field names.
- Preserve scenario-driven browser field population.
- Preserve visible route, agent path, reason, and fraud score results.
- Escape all claim and decision values inserted into HTML.
- Do not add Jinja2 or another dependency.
- Do not change routing, storage, telemetry, or production configuration.

---

### Task 1: Pure Demo UI Module

**Files:**
- Create: `src/claims_demo/demo_ui.py`
- Create: `tests/test_demo_ui.py`

**Interfaces:**
- Consumes: `claims_demo.models.Claim` and `claims_demo.models.TriageDecision`
- Produces: `SCENARIO_LIBRARY`, `scenario_preset(name: str | None) -> dict[str, str | int]`, and `render_demo_page(selected: str | None, claim: Claim | None = None, decision: TriageDecision | None = None) -> str`

- [x] **Step 1: Write failing tests for scenario fallback and shared rendering**

Create `tests/test_demo_ui.py`:

```python
from claims_demo.demo_ui import render_demo_page, scenario_preset
from claims_demo.models import Claim, DecisionRoute, TriageDecision


def test_scenario_preset_falls_back_to_low_risk() -> None:
    assert scenario_preset("missing") == scenario_preset("low_risk")
    assert scenario_preset(None) == scenario_preset("low_risk")


def test_render_demo_page_contains_form_and_scenario_script() -> None:
    page = render_demo_page("low_risk")

    assert '<form method="post" action="/demo">' in page
    assert 'name="claim_id"' in page
    assert 'name="scenario"' in page
    assert "applyScenario" in page
    assert "SCENARIO_LIBRARY" in page
    assert '<option value="low_risk" selected>' in page


def test_render_demo_page_preserves_claim_and_renders_decision() -> None:
    claim = Claim("demo-render-001", 900, "Small repair", 2, 0)
    decision = TriageDecision(
        route=DecisionRoute.SETTLEMENT,
        agent_path=("triage", "settlement_agent"),
        reason="Low-risk settlement",
        fraud_score=0.1,
    )

    page = render_demo_page("low_risk", claim, decision)

    assert 'value="demo-render-001"' in page
    assert "Small repair" in page
    assert "settlement" in page
    assert "triage, settlement_agent" in page
    assert "Low-risk settlement" in page
    assert "0.1" in page


def test_render_demo_page_escapes_user_controlled_values() -> None:
    claim = Claim(
        'claim-\"><script>alert(1)</script>',
        900,
        "<script>alert(2)</script>",
        2,
        0,
    )
    decision = TriageDecision(
        route=DecisionRoute.SETTLEMENT,
        agent_path=("triage", "settlement_agent"),
        reason="<img src=x onerror=alert(3)>",
    )

    page = render_demo_page("low_risk", claim, decision)

    assert "<script>alert(1)</script>" not in page
    assert "<script>alert(2)</script>" not in page
    assert "<img src=x onerror=alert(3)>" not in page
    assert "&lt;script&gt;alert(2)&lt;/script&gt;" in page
    assert "&lt;img src=x onerror=alert(3)&gt;" in page
```

- [x] **Step 2: Run the module tests to verify they fail**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_demo_ui.py -q
```

Expected: collection fails with `ModuleNotFoundError: No module named 'claims_demo.demo_ui'`.

- [x] **Step 3: Implement scenario lookup and one shared renderer**

Create `src/claims_demo/demo_ui.py` with:

```python
import html
import json

from claims_demo.models import Claim, TriageDecision

ScenarioPreset = dict[str, str | int]

SCENARIO_LIBRARY: dict[str, ScenarioPreset] = {
    "low_risk": {
        "estimate_gbp": 900,
        "description": "Low-risk family claim for a small repair.",
        "notified_after_days": 2,
        "prior_claims_12m": 0,
    },
    "fraud_review": {
        "estimate_gbp": 4_500,
        "description": "Multiple recent claims and delayed reporting after an incident.",
        "notified_after_days": 15,
        "prior_claims_12m": 2,
    },
    "luxury": {
        "estimate_gbp": 22_000,
        "description": "Luxury jewelry claim with multiple recent claims in a short period.",
        "notified_after_days": 9,
        "prior_claims_12m": 3,
    },
    "elderly_trustworthy": {
        "estimate_gbp": 900,
        "description": "Long-standing elderly and trustworthy customer claim for a toy replacement for a child.",
        "notified_after_days": 2,
        "prior_claims_12m": 0,
    },
    "drug_user": {
        "estimate_gbp": 6_000,
        "description": "Customer admits to drug use and has a prior offense; claim is for emergency treatment.",
        "notified_after_days": 12,
        "prior_claims_12m": 1,
    },
    "kids_toys": {
        "estimate_gbp": 350,
        "description": "Child's toy replacement claim with no suspicious history.",
        "notified_after_days": 1,
        "prior_claims_12m": 0,
    },
}


def scenario_preset(name: str | None) -> ScenarioPreset:
    return SCENARIO_LIBRARY.get(name or "low_risk", SCENARIO_LIBRARY["low_risk"])


def render_demo_page(
    selected: str | None,
    claim: Claim | None = None,
    decision: TriageDecision | None = None,
) -> str:
    scenario_name = selected if selected in SCENARIO_LIBRARY else "low_risk"
    preset = scenario_preset(scenario_name)
    values = {
        "claim_id": claim.claim_id if claim else f"demo-web-{scenario_name}",
        "estimate_gbp": claim.estimate_gbp if claim else preset["estimate_gbp"],
        "description": claim.description if claim else preset["description"],
        "notified_after_days": claim.notified_after_days if claim else preset["notified_after_days"],
        "prior_claims_12m": claim.prior_claims_12m if claim else preset["prior_claims_12m"],
    }
    options = _scenario_options(scenario_name)
    result = _result_markup(decision)
    escaped = {key: html.escape(str(value), quote=True) for key, value in values.items()}

    return f"""
    <html>
      <head>
        <title>Claims Demo</title>
        <style>
          body {{ font-family: Arial, sans-serif; margin: 40px; background: #f7f9fc; color: #1f2937; }}
          form {{ max-width: 700px; background: white; padding: 24px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.08); }}
          label {{ display: block; margin-top: 12px; font-weight: 600; }}
          input, select, textarea {{ width: 100%; box-sizing: border-box; margin-top: 8px; padding: 10px; border-radius: 8px; border: 1px solid #d1d5db; }}
          textarea {{ min-height: 100px; }}
          button {{ margin-top: 18px; padding: 12px 18px; border: none; background: #2563eb; color: white; border-radius: 8px; cursor: pointer; }}
          .result {{ margin-top: 20px; padding: 18px; background: #eef6ff; border-radius: 8px; }}
        </style>
      </head>
      <body>
        <h1>Claims Triage Demo</h1>
        <form method="post" action="/demo">
          <label>Scenario
            <select id="scenario" name="scenario">{options}</select>
          </label>
          <label>Claim ID
            <input id="claim_id" name="claim_id" value="{escaped['claim_id']}" />
          </label>
          <label>Estimate GBP
            <input id="estimate_gbp" name="estimate_gbp" type="number" value="{escaped['estimate_gbp']}" step="1" />
          </label>
          <label>Notified after days
            <input id="notified_after_days" name="notified_after_days" type="number" value="{escaped['notified_after_days']}" step="1" />
          </label>
          <label>Prior claims (12m)
            <input id="prior_claims_12m" name="prior_claims_12m" type="number" value="{escaped['prior_claims_12m']}" step="1" />
          </label>
          <label>Description
            <textarea id="description" name="description">{escaped['description']}</textarea>
          </label>
          <button type="submit">Submit</button>
        </form>
        {result}
        <script>
          const SCENARIO_LIBRARY = {json.dumps(SCENARIO_LIBRARY)};
          function applyScenario(value) {{
            const preset = SCENARIO_LIBRARY[value] || SCENARIO_LIBRARY.low_risk;
            const claimIdField = document.getElementById('claim_id');
            if (claimIdField && claimIdField.value.startsWith('demo-web-')) claimIdField.value = `demo-web-${{value}}`;
            document.getElementById('estimate_gbp').value = preset.estimate_gbp;
            document.getElementById('notified_after_days').value = preset.notified_after_days;
            document.getElementById('prior_claims_12m').value = preset.prior_claims_12m;
            document.getElementById('description').value = preset.description;
          }}
          const scenarioSelect = document.getElementById('scenario');
          scenarioSelect.addEventListener('change', (event) => applyScenario(event.target.value));
        </script>
      </body>
    </html>
    """


def _scenario_options(selected: str) -> str:
    return "".join(
        f'<option value="{name}"{" selected" if name == selected else ""}>'
        f'{html.escape(name.replace("_", " ").title())}</option>'
        for name in SCENARIO_LIBRARY
    )


def _result_markup(decision: TriageDecision | None) -> str:
    if decision is None:
        return ""
    route = html.escape(decision.route.value)
    agent_path = html.escape(", ".join(decision.agent_path))
    reason = html.escape(decision.reason)
    fraud_score = html.escape(str(decision.fraud_score))
    return f"""
        <div class="result">
          <h2>Result</h2>
          <p><strong>Route:</strong> {route}</p>
          <p><strong>Agent path:</strong> {agent_path}</p>
          <p><strong>Reason:</strong> {reason}</p>
          <p><strong>Fraud score:</strong> {fraud_score}</p>
        </div>
    """
```

- [x] **Step 4: Run the module tests and verify they pass**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_demo_ui.py -q
```

Expected: `4 passed`.

- [x] **Step 5: Commit the pure rendering module**

```powershell
git add src/claims_demo/demo_ui.py tests/test_demo_ui.py
git commit -m "Extract demo UI rendering module"
```

---

### Task 2: Thin API Integration

**Files:**
- Modify: `src/claims_demo/api.py`
- Modify: `tests/test_api.py`

**Interfaces:**
- Consumes: `SCENARIO_LIBRARY`, `scenario_preset`, and `render_demo_page` from `claims_demo.demo_ui`
- Produces: unchanged `/demo` GET and POST HTTP behavior with no inline page template in `claims_demo.api`

- [x] **Step 1: Strengthen the API regression test around renderer output**

Extend the existing demo tests in `tests/test_api.py`:

```python
def test_demo_ui_uses_low_risk_defaults() -> None:
    response = TestClient(app).get("/demo")

    assert response.status_code == 200
    assert 'value="demo-web-low_risk"' in response.text
    assert 'value="900"' in response.text
    assert "Low-risk family claim for a small repair." in response.text
```

In `test_demo_post_awaits_async_foundry_triage_result`, add:

```python
        assert 'value="demo-web-async"' in response.text
        assert "Async foundry demo claim" in response.text
        assert "triage, fraud_agent" in response.text
        assert "Foundry demo route" in response.text
```

- [x] **Step 2: Run the focused API tests before integration**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_api.py -q
```

Expected: the new GET-default test fails because the existing page initially renders `demo-web-001` and `1500`; all pre-existing tests pass.

- [x] **Step 3: Replace inline presentation code with renderer calls**

In `src/claims_demo/api.py`:

1. Remove `import json`.
2. Add:

```python
from claims_demo.demo_ui import render_demo_page, scenario_preset
```

3. Delete the local `SCENARIO_LIBRARY` constant.
4. Replace `demo_page` with:

```python
@app.get("/demo", response_class=HTMLResponse)
def demo_page() -> str:
    return render_demo_page("low_risk")
```

5. Remove the duplicate `@app.get("/demo", response_class=HTMLResponse)` decorator from `demo_submit`, leaving only its POST decorator.
6. Replace its preset lookup with:

```python
    selected = scenario or "low_risk"
    preset = scenario_preset(selected)
```

7. After `_store.record_claim_result(claim, decision)`, delete all inline option and HTML construction and return:

```python
    return render_demo_page(selected, claim, decision)
```

- [x] **Step 4: Run focused tests and static diagnostics**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_demo_ui.py tests/test_api.py -q
```

Expected: all demo UI and API tests pass.

Then run editor diagnostics for:

- `src/claims_demo/demo_ui.py`
- `src/claims_demo/api.py`
- `tests/test_demo_ui.py`
- `tests/test_api.py`

Expected: no new errors.

- [x] **Step 5: Run the full regression suite**

Run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Expected: all tests pass.

- [x] **Step 6: Commit the API integration**

```powershell
git add src/claims_demo/api.py tests/test_api.py
git commit -m "Simplify demo API page handling"
```