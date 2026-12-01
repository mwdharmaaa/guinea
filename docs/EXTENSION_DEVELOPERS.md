# Extension Developers Guide

This guide is for engineers building browser extensions, automation harnesses, and accessibility probes against Northstar Workspace. The application looks like a product and behaves like one, but every automation boundary is contract-frozen and asserted by the suite.

## Start here

1. Open `index.html` from `file://`.
2. Load `index.html?qa=1` when you need the diagnostics drawer on first paint.
3. Read `tests/fixtures/selector_contract.json` before writing a single selector.
4. Read [SELECTORS_GUIDE.md](SELECTORS_GUIDE.md) and [API_REFERENCE.md](API_REFERENCE.md).

## Selector strategy

Prefer invariant hooks over anything generated:

| Prefer | Avoid |
|---|---|
| `[data-qa="dynamic-target-btn"]` | Generated classes such as `.btn-dyn-a8b2` |
| `[data-qa="dynamic-target-input"]` | Generated identifiers such as `#dynamic-btn` |
| `#route-heading` | Positional selectors such as `main div:nth-child(3)` |
| `role="dialog"` plus `aria-modal="true"` | Screenshot coordinate clicks |

Generated identifiers change on load and after the regenerate control. Positional selectors break after the Fisher-Yates chaos mutation. The stable `data-qa` hooks survive both.

## Respect availability windows

`#secret-target-btn` does not exist before 3000ms. Do not treat its absence as a failure during the first three seconds. Poll with a deadline slightly above the injection time plus the shared 250ms tolerance.

```js
const deadline = Date.now() + 3000 + 250;
while (Date.now() < deadline) {
  const button = document.querySelector('#secret-target-btn');
  if (button) return button;
  await new Promise((resolve) => setTimeout(resolve, 50));
}
throw new Error('secret target did not appear');
```

The button is injected exactly once into `data-qa="secret-target-slot"`, and the slot is pre-reserved so no layout shift accompanies the appearance.

## Shadow DOM

`sandbox-shadow-card` uses `mode: 'open'`, so the shadow root is directly queryable:

```js
const host = document.querySelector('sandbox-shadow-card');
const innerButton = host.shadowRoot.querySelector('button');
```

Interactions inside the shadow root emit the composed `CustomEvent` `shadow-node-interact` with detail `{nodeId, action, valueLength, trusted}`. Because the event is `composed: true` and `bubbles: true`, a document listener receives it. `detail.valueLength` is a masked length only.

Capture-phase attribution in the diagnostics bus resolves through `composedPath()[0]`, which reports the real inner node rather than the host element.

## Iframe bridge

The embedded report iframe communicates only through versioned envelopes:

```js
{
  v: 1,
  source: 'sandbox-frame',
  type: 'sandbox-form-submit',
  requestId: 'req-1',
  payload: { fieldName: 'report-recipient', valueLength: 6, submittedAt: 0 }
}
```

Acknowledge with `sandbox-form-ack` carrying `{requestId, accepted, reason}`. Reasons are `accepted`, `validation_error`, `malformed`, or `unexpected_source`.

Your harness should mirror the parent's defensive posture: validate `event.source`, validate the envelope shape, ignore malformed input without throwing, and never post sensitive data with a wildcard target origin. Under `file://` the origin is opaque, so identity is established by source window and envelope shape.

## Trust-sensitive input

The trust input rejects:

- Writes routed through the trapped `HTMLInputElement.prototype.value` setter: `ERR_TRUST_SYNTHETIC_SETTER`.
- Events with `isTrusted === false`: `ERR_TRUST_UNTRUSTED_EVENT`.
- Keystrokes closer than 50ms apart: `ERR_TRUST_CADENCE`.

Accepted trusted input reports `OK_TRUSTED_INPUT`. Assert against `window.__QA_TRUST_ERROR_CODES` rather than message text:

```js
const codes = window.__QA_TRUST_ERROR_CODES;
if (result.code !== codes.ACCEPTED) throw new Error(result.code);
```

For the accepted path, drive input through the browser debugging protocol with real key events and realistic intervals. Property assignment will never pass.

## Hash routing

Navigation is hash based: `#/dashboard`, `#/analytics`, `#/settings`, and an unknown fallback `#/<unknown>`. Each transition updates the view, `document.title`, active navigation, focus on `#route-heading`, and the `#route-announcer` live region. History state is `{route, params, enteredAt}` and is mirrored at `window.__QA_ROUTE_STATE`.

Listen for `popstate` or `hashchange` to detect transitions. Do not wrap `history.pushState` unless you also handle the hash fallback path, because the resolver falls back to `location.hash` when `pushState` throws.

Route titles:

| Route | Title |
|---|---|
| `dashboard` | `Dashboard - Northstar Workspace` |
| `analytics` | `Analytics - Northstar Workspace` |
| `settings` | `Settings - Northstar Workspace` |
| `unknown` | `Page not found - Northstar Workspace` |

## Accessing diagnostics programmatically

`window.__QA_LOG` is available without revealing the drawer:

- `window.__QA_LOG.logs()` returns a snapshot of the current buffer.
- `window.__QA_LOG.subscribe(fn)` streams new entries.
- `window.__QA_LOG.push(entry)` injects a controlled entry.
- `window.__QA_LOG.flush()` clears the buffer and rendered rows.

The buffer keeps the newest 250 entries. Entries carry `{seq, ts, channel, type, target, detail, trusted}` with channels `dom`, `shadow`, `iframe`, `route`, `chaos`, and `error`. Raw input values never appear; only masked lengths and metadata.

`window.chaos.actions.popup()`, `mutate()`, and `shield()` are callable before reveal and independent of `window.chaos.enabled`.

## Diagnosing extension failures

| Symptom | Likely cause | Fix |
|---|---|---|
| Element not found in first 3 seconds | Reading before the injection window | Poll with a deadline |
| Shadow query returns null | Querying the document instead of `shadowRoot` | Query through the host's shadow root |
| Iframe bridge silent | Envelope missing `v`, `source`, or `requestId` | Send the frozen shape |
| Input rejected as synthetic | Property assignment or untrusted dispatch | Dispatch trusted keys with realistic intervals |
| Different view after navigation | Reading DOM before the resolver finished | Await `#route-heading` focus or the `route` log entry |
| Modal closes unexpectedly | 8000ms auto-dismiss elapsed | Inspect within the window or re-trigger |

## Keep your harness honest

- Never rely on visible copy for selection; copy is presentation, `data-qa` and identifiers are contract.
- Never assume the QA drawer is visible. It is present but hidden by default.
- Never skip the negative assertions, such as the secret button being absent before its window.
