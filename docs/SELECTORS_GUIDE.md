# Selectors Guide

`tests/fixtures/selector_contract.json` is the single source of truth for every selector, identifier, data attribute, event name, route, and timing constant. This page mirrors that contract for humans. If this page and the fixture disagree, the fixture wins and this page is a defect.

## Invariant data attributes

| Selector | Surface | Availability |
|---|---|---|
| `data-qa="dynamic-target-btn"` | Dashboard dynamic action card button | Always |
| `data-qa="dynamic-target-input"` | Dashboard dynamic action card input | Always |
| `data-qa="secret-target-slot"` | Pre-reserved injection container | Always (empty before 3000ms) |
| `data-qa="profile-form"` | Settings profile form root | Settings route |
| `data-qa="profile-name"` | Profile name field | Settings route |
| `data-qa="profile-email"` | Profile email field | Settings route |
| `data-qa="profile-submit"` | Profile submit control | Settings route |
| `data-qa="form-status"` | Profile status region | Settings route |
| `data-qa="event-log"` | Diagnostics log region | Always present, hidden until reveal |
| `data-qa="event-log-row"` | Rendered log row | One per buffered entry |
| `data-qa="event-log-filter-channel"` | Channel filter control | Always present, hidden until reveal |
| `data-qa="event-log-search"` | Log search field | Always present, hidden until reveal |
| `data-qa="event-log-copy"` | Copy log control | Always present, hidden until reveal |
| `data-qa="event-log-size-toggle"` | Log size toggle | Always present, hidden until reveal |

`data-qa="secret-target-slot"` is present from first paint. `#secret-target-btn` is absent until the 3000ms injection and then appears exactly once inside that slot.

## Stable identifiers

| Identifier | Role |
|---|---|
| `#secret-target-btn` | Injected target button, present after 3000ms |
| `#demo-modal` | Modal dialog root |
| `#demo-modal-title` | Modal accessible name target |
| `#route-heading` | Active route heading, `tabindex="-1"` |
| `#route-announcer` | Route live region, `role="status"`, `aria-live="polite"` |
| `#event-log` | Diagnostics log region, `role="log"` |
| `#event-log-filter-channel` | Channel filter |
| `#event-log-search` | Search input |
| `#event-log-copy` | Copy control |
| `#event-log-size-toggle` | Size toggle |
| `#product-content` | Embedded product JSON, `type="application/json"` |

## Custom element

| Item | Value |
|---|---|
| Tag | `<sandbox-shadow-card>` |
| Shadow mode | `open` |
| Query path | `host.shadowRoot.querySelector(...)` |
| Emitted event | `shadow-node-interact` |
| Event flags | `bubbles: true`, `composed: true` |
| Detail shape | `{nodeId, action, valueLength, trusted}` |

## Routes and URLs

| Route name | Hash URL | Active navigation | Document title |
|---|---|---|---|
| `dashboard` | `#/dashboard` | Dashboard item | `Dashboard - Northstar Workspace` |
| `analytics` | `#/analytics` | Analytics item | `Analytics - Northstar Workspace` |
| `settings` | `#/settings` | Settings item | `Settings - Northstar Workspace` |
| `unknown` | `#/<unknown>` | No item active | `Page not found - Northstar Workspace` |

History state shape is `{route, params, enteredAt}`. The current state is mirrored at `window.__QA_ROUTE_STATE`.

## Account affordance

The header account control is a plain link to `#/settings` whose accessible name is `Account settings`. It is not an interactive menu and exposes no `aria-haspopup`.

## Timing windows

| Constant | Value | Meaning |
|---|---|---|
| `secretInjectionMs` | 3000 | Delay before `#secret-target-btn` injection |
| `modalAutoDismissMs` | 8000 | Modal auto-dismiss delay |
| `profileSubmitLoadingMs` | 300 | Client-side profile submit loading window |
| `timingToleranceMs` | 250 | Accepted scheduling tolerance in tests |

## Identifier regeneration and mutation

The dynamic action card regenerates its `id` and `class` values on load and on request. The Fisher-Yates chaos action reorders the dashboard cards. Both operations preserve the stable `data-qa` hooks and the underlying element identity, so `[data-qa="dynamic-target-btn"]` resolves to exactly one authoritative element before and after either operation.

## Fragility ranking

| Selector strategy | Example | Fragility | Use |
|---|---|---|---|
| Generated class | `.btn-dyn-a8b2` | Breaks on regeneration | No |
| Positional index | `div:nth-child(3)` | Breaks on mutation | No |
| Generated identifier | `#dynamic-btn` | Breaks on regeneration | No |
| Frozen data attribute | `[data-qa="dynamic-target-btn"]` | Stable | Yes |
| Frozen identifier | `#route-heading` | Stable | Yes |
| ARIA role and state | `role="dialog"` with `aria-modal="true"` | Stable | Yes |

## Resolution rules for automated suites

1. Resolve each frozen selector only inside its contract-defined availability window. `#secret-target-btn` does not exist before 3000ms.
2. Resolve hidden QA controls through the DOM, never through visibility. They are present with the `hidden` attribute.
3. Cross the shadow boundary explicitly with `shadowRoot`, and cross the iframe boundary through the frame document or the postMessage bridge.
4. Assert exactly one authoritative element per frozen selector after reload, identifier regeneration, and card mutation.
5. Never derive a selector from generated identifiers, inline styles, or DOM position.
