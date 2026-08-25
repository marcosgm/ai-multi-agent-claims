import json
import os
from inspect import isawaitable
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from claims_demo.agents import SyntheticAgentRuntime, TriageService
from claims_demo.foundry import FoundryTriageService
from claims_demo.models import Claim, TriageDecision
from claims_demo.store import ClaimStore, render_review_queue
from claims_demo.telemetry import configure_telemetry


def maybe_instrument_app() -> None:
    if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        FastAPIInstrumentor.instrument_app(app)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        configure_telemetry()
        maybe_instrument_app()
    yield


app = FastAPI(
    title="Claims Agent Observability Demo",
    version="0.3.1",
    lifespan=lifespan,
)

if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    configure_telemetry()
    maybe_instrument_app()

def create_triage_service() -> Any:
    runtime = os.environ.get("AGENT_RUNTIME")
    project_endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")

    if runtime is not None:
        runtime = runtime.lower()
        if runtime == "synthetic":
            return TriageService(SyntheticAgentRuntime())
        if runtime == "foundry":
            return FoundryTriageService.from_environment()
        raise RuntimeError("AGENT_RUNTIME must be synthetic or foundry")

    if project_endpoint:
        return FoundryTriageService.from_environment()

    return TriageService(SyntheticAgentRuntime())


_triage_service = create_triage_service()
_store = ClaimStore.from_environment()
_store.initialize()


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/human-review", response_class=HTMLResponse)
def human_review() -> str:
    rows = _store.list_human_review_queue()
    return render_review_queue(rows)


SCENARIO_LIBRARY = {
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


@app.get("/demo", response_class=HTMLResponse)
def demo_page() -> str:
    scenario_options = "".join(
        f"<option value=\"{name}\">{name.replace('_', ' ').title()}</option>" for name in SCENARIO_LIBRARY
    )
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
            <select id="scenario" name="scenario">
              {scenario_options}
            </select>
          </label>
          <label>Claim ID
            <input id="claim_id" name="claim_id" value="demo-web-001" />
          </label>
          <label>Estimate GBP
            <input id="estimate_gbp" name="estimate_gbp" type="number" value="1500" step="1" />
          </label>
          <label>Notified after days
            <input id="notified_after_days" name="notified_after_days" type="number" value="0" step="1" />
          </label>
          <label>Prior claims (12m)
            <input id="prior_claims_12m" name="prior_claims_12m" type="number" value="0" step="1" />
          </label>
          <label>Description
            <textarea id="description" name="description">Synthetic claim from the web UI.</textarea>
          </label>
          <button type="submit">Submit</button>
        </form>
        <script>
          const SCENARIO_LIBRARY = {json.dumps(SCENARIO_LIBRARY)};
          function applyScenario(value) {{
            const preset = SCENARIO_LIBRARY[value] || SCENARIO_LIBRARY.low_risk;
            const claimIdField = document.getElementById('claim_id');
            const estimateField = document.getElementById('estimate_gbp');
            const notifiedField = document.getElementById('notified_after_days');
            const priorClaimsField = document.getElementById('prior_claims_12m');
            const descriptionField = document.getElementById('description');

            if (claimIdField && claimIdField.value.startsWith('demo-web-')) {{
              claimIdField.value = `demo-web-${{value}}`;
            }}
            if (estimateField) estimateField.value = preset.estimate_gbp;
            if (notifiedField) notifiedField.value = preset.notified_after_days;
            if (priorClaimsField) priorClaimsField.value = preset.prior_claims_12m;
            if (descriptionField) descriptionField.value = preset.description;
          }}

          const scenarioSelect = document.getElementById('scenario');
          if (scenarioSelect) {{
            scenarioSelect.addEventListener('change', (event) => applyScenario(event.target.value));
            applyScenario(scenarioSelect.value);
          }}
        </script>
      </body>
    </html>
    """


@app.get("/demo", response_class=HTMLResponse)
@app.post("/demo", response_class=HTMLResponse)
async def demo_submit(
    scenario: str | None = None,
    claim_id: str = Form(default="demo-web-001"),
    estimate_gbp: float = Form(default=1500.0),
    description: str = Form(default="Synthetic claim from the web UI."),
    notified_after_days: int = Form(default=0),
    prior_claims_12m: int = Form(default=0),
) -> str:
    selected = scenario or "low_risk"
    preset = SCENARIO_LIBRARY.get(selected, SCENARIO_LIBRARY["low_risk"])
    claim = Claim(
        claim_id=claim_id or f"demo-web-{selected}",
        estimate_gbp=float(estimate_gbp) if estimate_gbp is not None else float(preset["estimate_gbp"]),
        description=description or preset["description"],
        notified_after_days=int(notified_after_days) if notified_after_days is not None else int(preset["notified_after_days"]),
        prior_claims_12m=int(prior_claims_12m) if prior_claims_12m is not None else int(preset["prior_claims_12m"]),
    )

    raw_decision = _triage_service.triage(claim)
    decision = await raw_decision if isawaitable(raw_decision) else raw_decision
    _store.record_claim_result(claim, decision)

    scenario_options = "".join(
        f"<option value=\"{name}\" {'selected' if name == selected else ''}>{name.replace('_', ' ').title()}</option>" for name in SCENARIO_LIBRARY
    )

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
            <select id="scenario" name="scenario">
              {scenario_options}
            </select>
          </label>
          <label>Claim ID
            <input id="claim_id" name="claim_id" value="{claim.claim_id}" />
          </label>
          <label>Estimate GBP
            <input id="estimate_gbp" name="estimate_gbp" type="number" value="{claim.estimate_gbp}" step="1" />
          </label>
          <label>Notified after days
            <input id="notified_after_days" name="notified_after_days" type="number" value="{claim.notified_after_days}" step="1" />
          </label>
          <label>Prior claims (12m)
            <input id="prior_claims_12m" name="prior_claims_12m" type="number" value="{claim.prior_claims_12m}" step="1" />
          </label>
          <label>Description
            <textarea id="description" name="description">{claim.description}</textarea>
          </label>
          <button type="submit">Submit</button>
        </form>
        <div class="result">
          <h2>Result</h2>
          <p><strong>Route:</strong> {decision.route.value}</p>
          <p><strong>Agent path:</strong> {', '.join(decision.agent_path)}</p>
          <p><strong>Reason:</strong> {decision.reason}</p>
          <p><strong>Fraud score:</strong> {decision.fraud_score}</p>
        </div>
        <script>
          const SCENARIO_LIBRARY = {json.dumps(SCENARIO_LIBRARY)};
          function applyScenario(value) {{
            const preset = SCENARIO_LIBRARY[value] || SCENARIO_LIBRARY.low_risk;
            const claimIdField = document.getElementById('claim_id');
            const estimateField = document.getElementById('estimate_gbp');
            const notifiedField = document.getElementById('notified_after_days');
            const priorClaimsField = document.getElementById('prior_claims_12m');
            const descriptionField = document.getElementById('description');

            if (claimIdField && claimIdField.value.startsWith('demo-web-')) {{
              claimIdField.value = `demo-web-${{value}}`;
            }}
            if (estimateField) estimateField.value = preset.estimate_gbp;
            if (notifiedField) notifiedField.value = preset.notified_after_days;
            if (priorClaimsField) priorClaimsField.value = preset.prior_claims_12m;
            if (descriptionField) descriptionField.value = preset.description;
          }}

          const scenarioSelect = document.getElementById('scenario');
          if (scenarioSelect) {{
            scenarioSelect.addEventListener('change', (event) => applyScenario(event.target.value));
            applyScenario(scenarioSelect.value);
          }}
        </script>
      </body>
    </html>
    """


@app.post("/triage", response_model=TriageDecision)
async def triage(claim: Claim) -> TriageDecision:
    result = _triage_service.triage(claim)
    if isawaitable(result):
        decision = await result
    else:
        decision = result
    _store.record_claim_result(claim, decision)
    return decision
