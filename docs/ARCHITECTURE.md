# Architecture

## Delivery model

The entire application ships as a single `index.html` file containing styles, markup, runtime logic, and an embedded product content payload. There is no compiler, bundler, dev server, or dependency tree. The file is opened through `file://` and must behave identically on every load.

Everything below is implemented in one document, but the runtime is organized into explicit layers so behavior remains auditable.

## Layers

| Layer | Responsibility |
|---|---|
| Product shell markup | Header, brand, primary navigation, main route view, footer status, hidden diagnostics drawer |
| Route resolver | Hash parsing, `history.pushState`, `popstate`, `hashchange`, title updates, focus and announcement |
| Content store | Deterministic in-memory seed data, never persisted |
| Interaction surfaces | Dynamic action card, shadow partner widget, iframe report, profile form, combobox, trust input |
| Diagnostics bus | `window.__QA_LOG` ring buffer with capture-phase attribution |
| Chaos handle | `window.chaos` with `popup`, `mutate`, and `shield` actions |
| QA overlay controller | `?qa=1` and `Alt+Shift+Q` reveal, focus transfer, Escape close, focus restore |

## Document structure

- A single `h1` per route, owned by the active route view.
- Landmarks: `header`, `nav`, `main`, `aside` (diagnostics drawer), `footer`.
- A skip link targets the main landmark.
- `#route-heading` carries `tabindex="-1"` so route transitions can move focus deterministically.
- `#route-announcer` is a polite live region that announces the new route title.
- The header account affordance is a plain link to `#/settings` whose accessible name is `Account settings`.
- The diagnostics drawer is present in the DOM and hidden with the `hidden` attribute. QA surfaces are never lazily mounted.

## file:// hash routing and pushState fallback

The route resolver is hash based, so deep links work under `file://` where path-style routing cannot. Canonical routes:

| Route name | Canonical URL | Document title |
|---|---|---|
| `dashboard` | `#/dashboard` | `Dashboard - Northstar Workspace` |
| `analytics` | `#/analytics` | `Analytics - Northstar Workspace` |
| `settings` | `#/settings` | `Settings - Northstar Workspace` |
| `unknown` | `#/<unknown>` | `Page not found - Northstar Workspace` |

On every transition the resolver:

1. Builds state `{route, params, enteredAt}`.
2. Calls `history.pushState(state, '', '#/<route>')`.
3. If `pushState` throws (blocked or restricted environment), sets `location.hash = '#/<route>'` and rebuilds byte-equivalent state from the hash.
4. Updates the rendered view, the `document.title`, and the active navigation state.
5. Moves focus to `#route-heading` and announces the route through `#route-announcer`.
6. Mirrors the current state into `window.__QA_ROUTE_STATE` and emits a `route` log entry.

`popstate` and `hashchange` both resolve to the same pipeline, so browser back and forward restore the same view, title, navigation state, and mirrored state. An unknown hash resolves to the `unknown` route and still produces a real product view. No route transition performs a network request.

`window.__QA_ROUTE_STATE` is always shaped `{route, params, enteredAt}` and is replaced atomically on each transition.

## Embedded product content

Product copy and seeded data are embedded as JSON inside `<script id="product-content" type="application/json">`. The payload must be identical to `tests/fixtures/product_content.json`; the contract suite compares both. Frozen keys:

`brand.name`, `brand.tagline`, `nav.items[]`, `dashboard.kpis[]`, `dashboard.rows[]`, `analytics.series[]`, `activity.events[]`, `notifications[]`, `user.profile`, `empty_states{}`, `error_states{}`, `form_states{}`, `qa_surfaces{}`, `modal{}`, `event_log{}`, `route_titles{}`.

State is seeded in memory on every load. Nothing is hydrated from storage, so a reload always returns to the deterministic demo state. See [DATA_MODEL.md](DATA_MODEL.md).

## Async injection

`data-qa="secret-target-slot"` is a pre-reserved container with fixed dimensions and out-of-flow positioning. At exactly 3000ms a single `#secret-target-btn` is injected into that slot, once per load. Because the slot is reserved before injection, the appearance produces no layout shift.

The profile form submit path is deterministic on the client: a 300ms `loading` state followed by `success` or `validation_error`. No fetch, XHR, or beacon is involved.

## Shadow and iframe boundaries

`<sandbox-shadow-card>` attaches an open shadow root. Internal controls emit the composed `CustomEvent` `shadow-node-interact` with detail `{nodeId, action, valueLength, trusted}`; the event bubbles and crosses the shadow boundary. Detail carries masked lengths only.

The iframe report surface communicates through a versioned `postMessage` envelope `{v:1, source, type, requestId, payload}`. The iframe emits `sandbox-form-submit` with `{fieldName, valueLength, submittedAt}`. The parent replies with `sandbox-form-ack` carrying `{requestId, accepted, reason}` where reason is one of `accepted`, `validation_error`, `malformed`, `unexpected_source`. The parent validates `event.source === iframe.contentWindow` and the envelope shape, ignores malformed or unexpected-source messages without throwing, and never sends sensitive data with a wildcard target origin.

## QA overlay lifecycle

Default state is closed: `document.documentElement.dataset.qaOverlay === 'closed'`. The overlay is revealed by `?qa=1` on load or by `Alt+Shift+Q` at any time. Contract details are documented in [API_REFERENCE.md](API_REFERENCE.md) and [SHORTCUTS.md](SHORTCUTS.md).

Opening through the shortcut stores `document.activeElement`, focuses the first focusable control in the diagnostics drawer, and sets `window.chaos.enabled = true`. Escape or the close affordance reverses all three: `qaOverlay` returns to `closed`, `window.chaos.enabled` returns to `false`, and focus returns to the stored element when it is still connected, otherwise to `body`. Opening through `?qa=1` does not transfer focus.

## Diagnostics bus

`window.__QA_LOG` exposes `push(entry)`, `subscribe(fn)`, `flush()`, and `logs()`. Entries are shaped `{seq, ts, channel, type, target, detail, trusted}` with channel restricted to `dom`, `shadow`, `iframe`, `route`, `chaos`, or `error`. Attribution uses capture-phase listeners and `composedPath()[0]`, which is what makes shadow-internal interactions attributable to their real node. The buffer is a 250-entry FIFO.

Detail objects record metadata and masked lengths only. Raw trust input and raw form values are never stored, rendered, or copied.

## Constraints that shape the design

- No external assets or fonts: the design tokens and type stack resolve locally.
- No animations that force synchronous layout or long tasks.
- No observer, listener, or timer growth after repeated chaos actions.
- No persistent storage of input, credentials, tokens, or secrets.
