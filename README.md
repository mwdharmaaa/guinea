# Northstar Workspace

Northstar Workspace is a single-file product application shell that doubles as a deliberately preserved browser automation target. It renders a believable productivity workspace (brand header, primary navigation, dashboard, analytics, settings, notifications, activity feed) and freezes every selector, event, timing constant, and hash route that the automated suite depends on.

There is no build step, no package manager, no framework, and no network. One `index.html` file loads directly from `file://` and behaves identically on every reload.

## Why the product shell matters

The presentation layer is not a generic demo. A realistic application shell exercises the same automation boundaries production surfaces expose: regenerated element identifiers, open shadow roots, sandboxed iframes, asynchronous injection windows, custom ARIA comboboxes, trust-sensitive inputs, client-side hash routing, and unexpected modal interruptions. The interaction contract underneath that shell is frozen so the automated suite can assert real behavior instead of decorative markup.

In short: the shell is product-grade, and the automation contract is immovable.

## Run it

Open the file directly in a Chromium browser:

```bash
google-chrome index.html
```

The same file works through an absolute `file://` URL. Canonical entry points:

- `index.html#/dashboard`
- `index.html#/analytics`
- `index.html#/settings`
- `index.html#/<unknown>` (product-style not found view)

## Run the verification suite

The full containerized gate runs the offline audit, DOM contract suite, hook preservation suite, headless Chrome end-to-end suite, visual authenticity suite, accessibility suite, performance suite, and documentation contract suite:

```bash
bash tests/run_tests.sh
```

The documentation contract gate can also run on its own:

```bash
python3 tests/test_docs_contract.py
```

Static offline lint:

```bash
python3 tests/audit_offline.py
```

Build step:

```bash
echo 'no build required for static index.html'
```

## Frozen contract at a glance

| Contract item | Frozen value |
|---|---|
| Dynamic action button | `data-qa="dynamic-target-btn"` |
| Dynamic action input | `data-qa="dynamic-target-input"` |
| Secret injection slot | `data-qa="secret-target-slot"` |
| Secret button | `#secret-target-btn` after 3000ms |
| Shadow host | `<sandbox-shadow-card>` with `mode: "open"` |
| Shadow event | `shadow-node-interact` (bubbles, composed) |
| Iframe inbound message | `sandbox-form-submit` |
| Iframe outbound message | `sandbox-form-ack` |
| Envelope | `{v:1, source, type, requestId, payload}` |
| Ack reasons | `accepted`, `validation_error`, `malformed`, `unexpected_source` |
| Routes | `dashboard`, `analytics`, `settings`, `unknown` |
| Route URLs | `#/dashboard`, `#/analytics`, `#/settings`, `#/<unknown>` |
| Route state global | `window.__QA_ROUTE_STATE` |
| Secret injection | 3000ms |
| Modal auto-dismiss | 8000ms |
| Profile submit loading | 300ms |
| Timing tolerance | 250ms |
| Trust cadence threshold | 50ms |
| Trust codes | `ERR_TRUST_SYNTHETIC_SETTER`, `ERR_TRUST_UNTRUSTED_EVENT`, `ERR_TRUST_CADENCE`, `OK_TRUSTED_INPUT` |
| Event log buffer | 250 entries |
| Event log global | `window.__QA_LOG` |
| QA reveal query parameter | `?qa=1` |
| QA reveal shortcut | `Alt+Shift+Q` |
| QA overlay state | `document.documentElement.dataset.qaOverlay` (`open` or `closed`) |
| Chaos handle | `window.chaos` (`popup`, `mutate`, `shield`) |
| Account link | `#/settings` named `Account settings` |
| Embedded content script | `id="product-content"` |

Route titles:

- `Dashboard - Northstar Workspace`
- `Analytics - Northstar Workspace`
- `Settings - Northstar Workspace`
- `Page not found - Northstar Workspace`

## Repository layout

| Path | Purpose |
|---|---|
| `index.html` | Entire product shell, styles, runtime, and embedded content |
| `tests/run_tests.sh` | Single containerized entrypoint for every suite |
| `tests/audit_offline.py` | Static and runtime offline and persistence audit |
| `tests/test_sandbox.py` | DOM contract and behavior suite |
| `tests/test_headless_chrome.py` | Real browser end-to-end suite |
| `tests/test_accessibility.py` | Landmark, focus, ARIA, and keyboard regression suite |
| `tests/test_performance.py` | Long task, layout shift, and DOM growth budget |
| `tests/test_docs_contract.py` | Documentation versus runtime contract gate |
| `tests/fixtures/product_content.json` | Deterministic product copy and data |
| `tests/fixtures/selector_contract.json` | Single source of truth for frozen selectors and constants |
| `tests/fixtures/contract_schema.json` | JSON Schema for both fixtures |
| `docs/` | Architecture, contract, security, and verification documentation |

## Documentation map

- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API_REFERENCE.md)
- [Selectors guide](docs/SELECTORS_GUIDE.md)
- [Keyboard shortcuts](docs/SHORTCUTS.md)
- [Chaos engine](docs/CHAOS_ENGINE.md)
- [Security defense](docs/SECURITY_DEFENSE.md)
- [Data model](docs/DATA_MODEL.md)
- [Testing strategies](docs/TESTING_STRATEGIES.md)
- [Verification](docs/VERIFICATION.md)
- [Release checklist](docs/RELEASE_CHECKLIST.md)
- [Extension developers](docs/EXTENSION_DEVELOPERS.md)
- [Contributing](docs/CONTRIBUTING.md)
- [FAQ](docs/FAQ.md)
- [Changelog](docs/CHANGELOG.md)
- [Engineering notes](NOTES.md)
- [Release status](RELEASE_STATUS.md)

## Constraints

- No external fonts, images, scripts, styles, or network requests of any kind.
- No build step and no package manager dependency.
- No `localStorage`, `sessionStorage`, cookie, IndexedDB, Cache API, or `window.name` writes for user input, credentials, tokens, or secrets.
- No emojis and no em dashes in product copy, source, or documentation.
- Frozen selectors, timing constants, routes, events, and log semantics are not negotiable.
