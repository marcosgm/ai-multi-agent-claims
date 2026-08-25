import argparse
import asyncio
import json
import statistics
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

MAX_REQUESTS = 500
MAX_CONCURRENCY = 10
DEFAULT_ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1"})


@dataclass(frozen=True, slots=True)
class LoadTestConfig:
    base_url: str
    requests: int = 10
    concurrency: int = 1
    scenario: str = "mixed"
    execute: bool = False

    def __post_init__(self) -> None:
        if not 1 <= self.requests <= MAX_REQUESTS:
            raise ValueError(f"requests must be between 1 and {MAX_REQUESTS}")
        if not 1 <= self.concurrency <= MAX_CONCURRENCY:
            raise ValueError(f"concurrency must be between 1 and {MAX_CONCURRENCY}")
        valid_scenarios = {"mixed", "low_risk", "fraud_review", "high_value", "settlement"}
        if self.scenario not in valid_scenarios:
            raise ValueError("scenario must be mixed, low_risk, fraud_review, high_value, or settlement")


def validate_target(url: str, allowed_hosts: set[str] | frozenset[str] = DEFAULT_ALLOWED_HOSTS) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Load-test target must be an absolute HTTP(S) URL")
    if parsed.hostname not in allowed_hosts:
        raise ValueError("Load-test target is not allowlisted")


def synthetic_claim(run_id: str, sequence: int, scenario: str) -> dict[str, Any]:
    resolved_scenario = _resolve_scenario(sequence, scenario)
    claim = {
        "claim_id": f"{run_id}-{sequence:04d}",
        "estimate_gbp": 1_500,
        "description": "Synthetic load-test claim. No customer data.",
        "notified_after_days": 0,
        "prior_claims_12m": 0,
    }
    if resolved_scenario == "low_risk":
        claim.update(estimate_gbp=900, notified_after_days=2, prior_claims_12m=0)
    elif resolved_scenario == "fraud_review":
        claim.update(estimate_gbp=4_500, notified_after_days=15, prior_claims_12m=2)
    elif resolved_scenario == "high_value":
        claim.update(estimate_gbp=20_000, notified_after_days=10, prior_claims_12m=1)
    elif resolved_scenario == "settlement":
        claim.update(estimate_gbp=6_000, notified_after_days=3, prior_claims_12m=0)
    return claim


async def run_load_test(
    config: LoadTestConfig, allowed_hosts: set[str] | frozenset[str] = DEFAULT_ALLOWED_HOSTS
) -> dict[str, Any]:
    validate_target(config.base_url, allowed_hosts)
    run_id = str(uuid.uuid4())
    summary: dict[str, Any] = {
        "run_id": run_id,
        "dry_run": not config.execute,
        "requests_requested": config.requests,
        "concurrency": config.concurrency,
        "scenario": config.scenario,
        "target": config.base_url,
    }
    if not config.execute:
        summary["claims_preview"] = [
            synthetic_claim(run_id, index, config.scenario) for index in range(min(config.requests, 3))
        ]
        return summary

    semaphore = asyncio.Semaphore(config.concurrency)
    async with httpx.AsyncClient(timeout=30.0) as client:
        results = await asyncio.gather(
            *(
                _submit_claim(client, semaphore, config.base_url, synthetic_claim(run_id, index, config.scenario))
                for index in range(config.requests)
            )
        )

    latencies = [result["latency_ms"] for result in results]
    status_codes = Counter(str(result["status_code"]) for result in results)
    routes = Counter(result["route"] for result in results if result["route"])
    summary.update(
        status_codes=dict(status_codes),
        routes=dict(routes),
        errors=sum(1 for result in results if result["error"]),
        latency_ms={
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
            "p99": _percentile(latencies, 99),
        },
    )
    return summary


async def _submit_claim(
    client: httpx.AsyncClient, semaphore: asyncio.Semaphore, url: str, claim: dict[str, Any]
) -> dict[str, Any]:
    async with semaphore:
        started = time.perf_counter()
        try:
            response = await client.post(url, json=claim, headers={"x-loadtest-run-id": claim["claim_id"].rsplit("-", 1)[0]})
            route = response.json().get("route") if response.headers.get("content-type", "").startswith("application/json") else None
            return {
                "status_code": response.status_code,
                "route": route,
                "latency_ms": (time.perf_counter() - started) * 1_000,
                "error": False,
            }
        except httpx.HTTPError:
            return {
                "status_code": 0,
                "route": None,
                "latency_ms": (time.perf_counter() - started) * 1_000,
                "error": True,
            }


def _resolve_scenario(sequence: int, scenario: str) -> str:
    if scenario != "mixed":
        return scenario
    return ("settlement", "low_risk", "settlement", "low_risk", "fraud_review", "low_risk", "settlement", "low_risk")[sequence % 8]


def _percentile(values: list[float], percentile: int) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return round(values[0], 2)
    return round(statistics.quantiles(values, n=100)[percentile - 1], 2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit bounded synthetic claims to the demo API.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--requests", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--scenario", default="mixed")
    parser.add_argument("--allow-host", action="append", default=[])
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    allowed_hosts = set(DEFAULT_ALLOWED_HOSTS).union(args.allow_host)
    config = LoadTestConfig(
        base_url=args.base_url,
        requests=args.requests,
        concurrency=args.concurrency,
        scenario=args.scenario,
        execute=args.execute,
    )
    print(json.dumps(asyncio.run(run_load_test(config, allowed_hosts)), indent=2))


if __name__ == "__main__":
    main()
