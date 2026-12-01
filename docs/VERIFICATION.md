# Verification

## One-command gate

From the repository root:

```bash
bash tests/run_tests.sh
```

The script exits `0` only when every suite passes. Any failure prints the failing suite and the failing assertion, then exits non-zero.

## Individual suites

| Command | Verifies |
|---|---|
| `python3 tests/audit_offline.py` | Zero static external references and zero runtime network activity, plus no sensitive persistence |
| `python3 tests/test_sandbox.py` | Frozen DOM contract, routes, form states, chaos handles, log behavior |
| `python3 tests/test_headless_chrome.py` | Real Chrome execution of injection timing, shadow events, iframe bridge, navigation |
| `python3 tests/test_accessibility.py` | Landmarks, headings, focus management, ARIA state, keyboard reachability |
| `python3 tests/test_performance.py` | Long task, layout shift, log DOM cap, listener growth budgets |
| `python3 tests/test_docs_contract.py` | Documentation matches the frozen contract and runtime |

Build step for completeness:

```bash
echo 'no build required for static index.html'
```

## What the offline audit proves

- No HTTP or HTTPS reference exists in markup, styles, or scripts.
- No runtime request occurs in headless Chrome from first paint through the full interaction script.
- No `fetch`, `XMLHttpRequest`, `navigator.sendBeacon`, `WebSocket`, `EventSource`, or service worker registration exists.
- No remote font, image, script, style, `link` preload, preconnect, dns-prefetch, modulepreload, icon, `img` `src` or `srcset`, iframe `src`, `object` or `embed` `src`, media `src`, CSS `@import` or remote `url()`, form `action`, `meta` refresh, or `base href` points off-file.
- `file://` safety assumptions hold: hash routing only, no path-style deep link requirement.
- `localStorage`, `sessionStorage`, cookies, IndexedDB, Cache API, and `window.name` contain no user input, credentials, tokens, or secrets after interaction.

## What the contract suites prove

| Area | Assertion |
|---|---|
| Dynamic card | `data-qa="dynamic-target-btn"` and `data-qa="dynamic-target-input"` resolve after identifier regeneration |
| Secret injection | `#secret-target-btn` absent before 3000ms, present exactly once at or after 3000ms inside `data-qa="secret-target-slot"`, zero unexpected layout shift |
| Shadow boundary | `<sandbox-shadow-card>` exposes an open `shadowRoot`; `shadow-node-interact` fires with `{nodeId, action, valueLength, trusted}`, bubbles, and is composed |
| Iframe bridge | `sandbox-form-submit` and `sandbox-form-ack` envelopes validate, request identifiers correlate, malformed and unexpected-source messages are ignored without exceptions |
| Routing | `#/dashboard`, `#/analytics`, `#/settings`, and unknown fallback update view, title, active navigation, focus, announcement, and `window.__QA_ROUTE_STATE`; back, forward, and pushState fallback agree |
| Combobox | Roles, `aria-expanded`, `aria-activedescendant`, `aria-selected`, ArrowUp, ArrowDown, Enter, Escape, Tab, outside-click close |
| Trust input | Setter trap, untrusted event, cadence rejection at 50ms, accepted trusted path, stable codes |
| Profile form | `idle`, `loading` at 300ms, `success`, `validation_error`, inline polite status, zero network, route reset |
| Chaos | `window.chaos.enabled` default `false`, all three actions callable before reveal, popup dismisses at 8000ms, mutation preserves identity, shield intercepts pointer clicks |
| Event log | 250-entry FIFO, filters, search, copy, size toggle, `composedPath()[0]` attribution, redaction in entries, `logs()`, and copied text |
| QA reveal | `?qa=1` and `Alt+Shift+Q` toggle `document.documentElement.dataset.qaOverlay`, focus transfer and restore, `window.chaos.enabled` tracking |
| Accessibility | Landmarks, single `h1` per route, skip link, visible focus, modal focus trap and restore, keyboard reachable QA surfaces |
| Performance | Long task under 200ms, layout shift under 0.1 across the full lifetime, rendered rows capped at 250, no listener growth |

## Contract quick manifest

| Key | Value |
|---|---|
| Secret injection | 3000ms |
| Modal auto-dismiss | 8000ms |
| Profile submit loading | 300ms |
| Timing tolerance | 250ms |
| Cadence threshold | 50ms |
| Ring buffer capacity | 250 |
| Log channels | `dom`, `shadow`, `iframe`, `route`, `chaos`, `error` |
| QA query parameter | `qa=1` |
| QA shortcut | `Alt+Shift+Q` |
| QA dataset key | `qaOverlay` (`open`, `closed`) |
| Chaos global | `window.chaos` |
| Route state global | `window.__QA_ROUTE_STATE` |
| Trust code global | `window.__QA_TRUST_ERROR_CODES` |
| Log global | `window.__QA_LOG` |
| Account link | `#/settings` named `Account settings` |

## Manual spot checks

1. Open `index.html` from `file://` and confirm the dashboard renders with brand, navigation, KPI cards, activity feed, and notifications.
2. Reload and confirm the state and copy are identical.
3. Load `index.html?qa=1#/settings` and confirm the diagnostics drawer is open without focus being stolen from the page.
4. Press `Alt+Shift+Q` and confirm the drawer closes, `window.chaos.enabled` is `false`, and focus returns to where it was.
5. Open DevTools network panel, reload, and confirm zero requests.
6. Run the offline audit and confirm zero findings.

## Evidence of record

- `tests/run_tests.sh` exit code.
- Offline audit output.
- Documentation contract suite output.
- Release state in [RELEASE_STATUS.md](../RELEASE_STATUS.md).
