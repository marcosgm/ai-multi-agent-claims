import os
from inspect import isawaitable
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from claims_demo.agents import SyntheticAgentRuntime, TriageService
from claims_demo.demo_ui import render_demo_page, scenario_preset
from claims_demo.foundry import FoundryTriageService
from claims_demo.models import Claim, TriageDecision
from claims_demo.policy_tool import PolicyLookup, PolicyLookupTool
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
    version="0.4.0",
    lifespan=lifespan,
)

if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    configure_telemetry()
    maybe_instrument_app()

def create_triage_service(policy_lookup: PolicyLookup) -> Any:
    runtime = os.environ.get("AGENT_RUNTIME")
    project_endpoint = os.environ.get("FOUNDRY_PROJECT_ENDPOINT")

    if runtime is not None:
        runtime = runtime.lower()
        if runtime == "synthetic":
            return TriageService(SyntheticAgentRuntime(), policy_lookup)
        if runtime == "foundry":
            return FoundryTriageService.from_environment(policy_lookup)
        raise RuntimeError("AGENT_RUNTIME must be synthetic or foundry")

    if project_endpoint:
        return FoundryTriageService.from_environment(policy_lookup)

    return TriageService(SyntheticAgentRuntime(), policy_lookup)


_store = ClaimStore.from_environment()
_store.initialize()
_policy_lookup = PolicyLookupTool(_store)
_triage_service = create_triage_service(_policy_lookup)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"status": "ok", "database": _store.backend_status()}


@app.get("/human-review", response_class=HTMLResponse)
def human_review() -> str:
    rows = _store.list_human_review_queue()
    return render_review_queue(rows)


@app.get("/demo", response_class=HTMLResponse)
def demo_page() -> str:
    return render_demo_page("low_risk")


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
    preset = scenario_preset(selected)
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

    return render_demo_page(selected, claim, decision)


@app.post("/triage", response_model=TriageDecision)
async def triage(claim: Claim) -> TriageDecision:
    result = _triage_service.triage(claim)
    if isawaitable(result):
        decision = await result
    else:
        decision = result
    _store.record_claim_result(claim, decision)
    return decision
