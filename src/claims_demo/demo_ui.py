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