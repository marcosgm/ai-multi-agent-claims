# Demo UI Module Refactor

## Goal

Make `claims_demo.api` easier to maintain by moving demo-page presentation concerns into a dedicated module without changing the `/demo` workflow, URLs, or triage behavior.

## Module Boundary

Create `claims_demo.demo_ui` to own:

- the scenario library and scenario lookup
- scenario `<option>` generation
- the shared page markup, styles, and scenario-selection script
- optional result rendering after a claim is submitted
- HTML escaping for claim and decision values inserted into markup

The module will expose:

- `SCENARIO_LIBRARY`
- `scenario_preset(name)`
- `render_demo_page(selected, claim=None, decision=None)`

Small rendering helpers will remain private to the module.

`claims_demo.api` will continue to own:

- FastAPI route declarations
- form parsing and `Claim` construction
- synchronous or asynchronous triage invocation
- claim-result persistence
- passing the selected scenario, claim, and decision to the renderer

## Rendering Behavior

The GET route will render the form with the default low-risk scenario. The POST route will render the same shared page with submitted claim values and a result section. Selecting a scenario in the browser will continue to populate the editable claim fields.

Unknown or missing scenario names will resolve to `low_risk`. Existing route values, agent paths, reasons, and fraud scores will remain visible in the result section. User-controlled values will be escaped before insertion into HTML.

## Error Handling

The refactor will not add new error pages or change exception behavior. Validation, Foundry errors, and persistence errors will continue to follow the existing FastAPI behavior. Scenario fallback is handled entirely by `scenario_preset`.

## Testing

Tests will cover:

- initial `/demo` form rendering and scenario controls
- scenario fallback to `low_risk`
- POST rendering with an asynchronous triage result
- result content and submitted field preservation
- HTML escaping for user-controlled claim values

The existing API and Foundry tests must continue to pass.

## Non-Goals

- adopting Jinja2 or another template engine
- changing the visual design or form workflow
- moving the `/demo` routes into a separate FastAPI router
- changing claim routing, storage, telemetry, or production configuration