# Testing Strategies

## Suite map

| Suite | File | Focus |
|---|---|---|
| Offline audit | `tests/audit_offline.py` | Static and runtime network, persistence, sensitive field audit |
| DOM contract | `tests/test_sandbox.py` | Frozen selectors, routes, form states, chaos handles, log behavior |
| Browser end-to-end | `tests/test_headless_chrome.py` | Real Chrome execution of injection timing, shadow and iframe bridges, navigation |
| Accessibility | `tests/test_accessibility.py` | Landmarks, headings, focus, ARIA state, keyboard paths |
| Performance | `tests/test_performance.py` | Long tasks, layout shift, log DOM cap, listener growth |
| Documentation contract | `tests/test_docs_contract.py` | Documentation matches `selector_contract.json` and runtime |

The single entrypoint is:

```bash
bash tests/run_tests.sh
```

## Fixtures are the source of truth

`tests/fixtures/selector_contract.json` holds the frozen selectors, identifiers, events, routes, titles, timing constants, log schema, QA reveal keys, chaos flags, and trust codes. `tests/fixtures/product_content.json` holds deterministic product copy and seeded data, and must be byte-equivalent to the embedded `id="product-content"` JSON. `tests/fixtures/contract_schema.json` is the JSON Schema for both.

Suites read constants from fixtures rather than hardcoding literals, so a contract change is a deliberate fixture change reviewed in one place.

## Waiting discipline

| Window | Value | Rule |
|---|---|---|
| Secret injection | 3000ms | Poll for `#secret-target-btn`; assert absence before 3000ms and presence at or after 3000ms within 250ms tolerance |
| Modal auto-dismiss | 8000ms | Poll for closure; never sleep blindly past the tolerance |
| Profile loading | 300ms | Assert the `loading` state, then poll for `success` or `validation_error` |
| Timing tolerance | 250ms | Applied to every timing assertion |

Use condition polling with a deadline instead of fixed sleeps. Assert the negative case too: the secret button must not exist before its window opens.

## Real boundaries, no substitutes

- Cross the shadow boundary with `host.shadowRoot`, not with a document query that silently returns the host.
- Cross the iframe boundary with the frame document or by listening for `postMessage`.
- Never mock the unit under test. A log test that stubs the log bus proves nothing.
- Assert observable outcomes: DOM state, ARIA state, document title, route state mirror, log entries.

## Trust input testing

Synthetic `dispatchEvent` calls and direct `input.value` assignment must both be rejected. To test the accepted path, drive real key events through the browser debugging protocol so `isTrusted` is `true`, then space them above the 50ms cadence threshold.

Assert the returned codes against `window.__QA_TRUST_ERROR_CODES`:

- `ERR_TRUST_SYNTHETIC_SETTER`
- `ERR_TRUST_UNTRUSTED_EVENT`
- `ERR_TRUST_CADENCE`
- `OK_TRUSTED_INPUT`

## Route testing

For each of `#/dashboard`, `#/analytics`, `#/settings`, and an unknown hash:

1. Load the hash directly.
2. Assert the rendered view, `document.title`, active navigation state, and `window.__QA_ROUTE_STATE`.
3. Assert focus moved to `#route-heading` and `#route-announcer` carries the new title.
4. Exercise back and forward and assert identical results.
5. Simulate the `pushState` failure path and assert the hash fallback rebuilds identical state.
6. Assert no network request occurred and no persistent storage was written.

Expected titles:

| Route | Title |
|---|---|
| `dashboard` | `Dashboard - Northstar Workspace` |
| `analytics` | `Analytics - Northstar Workspace` |
| `settings` | `Settings - Northstar Workspace` |
| `unknown` | `Page not found - Northstar Workspace` |

## QA overlay testing

Default load asserts `document.documentElement.dataset.qaOverlay === 'closed'` and `window.chaos.enabled === false` while QA controls remain present in the DOM with the `hidden` attribute.

Reveal paths to cover:

- `?qa=1` opens on load without transferring focus.
- `Alt+Shift+Q` (code `KeyQ`, alt and shift true, ctrl and meta false, repeat false) toggles from the app DOM, including inside the open shadow root.
- The same combination does not fire from inside the iframe document.
- Escape closes and restores focus to the stored invoking element, or `body` when it is disconnected.

## Visual authenticity testing

Open the default route and read rendered visible text with `innerText` through real layout. `textContent` is not acceptable because hidden QA surfaces would leak their labels into the assertion. Assert product copy is present, the brand and navigation are visible, and no tester vocabulary appears in the rendered view.

## Accessibility testing

Assert landmarks, single `h1` per route, ordered headings, skip link, visible focus, modal `aria-modal` and accessible name, focus trap boundaries, focus restoration on auto-dismiss, combobox ARIA transitions, `role="log"` on the event log, and keyboard operation of every log control inside the revealed drawer.

## Performance budgets

| Metric | Budget |
|---|---|
| Long task during load | Under 200ms |
| Cumulative layout shift across full lifetime | Under 0.1 |
| Rendered log rows | At most 250 |
| Listener and DOM growth after repeated chaos actions | None beyond the frozen surfaces |

The layout shift measurement must span the 3000ms injection and the 8000ms modal dismissal. Missing headless Chrome is a failure, not a skip, because performance proof is part of acceptance.

## Documentation contract testing

`tests/test_docs_contract.py` reads `selector_contract.json` and fails when a documented selector, data attribute, identifier, event, route, hash URL, timing constant, envelope field, ack reason, trust code, shortcut, chaos flag, or reveal mechanism is missing or stale. Update the documentation in the same change as the fixture.

## Containerized execution

`tests/run_tests.sh` runs the Python and headless Chrome suites inside a Docker test container with CPU and RAM capped at 50 percent of host capacity, no host credential mounts, and no network where static checks allow it. Missing Docker, Python, or headless Chrome fails loudly rather than skipping.

## Failure triage order

1. Reproduce with the narrowest suite.
2. Check whether the fixture or the runtime drifted.
3. Inspect the actual DOM state, title, route mirror, and log entries.
4. Fix the drift at its source, then rerun the full gate.
