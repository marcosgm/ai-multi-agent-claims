import os
from inspect import isawaitable
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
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
    version="0.2.0",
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


@app.post("/triage", response_model=TriageDecision)
async def triage(claim: Claim) -> TriageDecision:
    result = _triage_service.triage(claim)
    if isawaitable(result):
        decision = await result
    else:
        decision = result
    _store.record_claim_result(claim, decision)
    return decision
