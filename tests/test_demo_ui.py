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