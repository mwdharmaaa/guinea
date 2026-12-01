# API Reference

All public automation handles are frozen. Anything documented on this page is asserted by the suite and must not drift during presentation work.

## `window.chaos`

Frozen chaos control handle. It exists on every load, before any reveal.

| Member | Type | Default | Semantics |
|---|---|---|---|
| `window.chaos.enabled` | boolean | `false` | Gates visible QA controls only. It never gates the action functions |
| `window.chaos.actions.popup` | function | present | Opens the modal interruption |
| `window.chaos.actions.mutate` | function | present | Applies the Fisher-Yates card mutation |
| `window.chaos.actions.shield` | function | present | Toggles the click shield over the primary action |

`popup`, `mutate`, and `shield` are callable regardless of `enabled`, including before any reveal. Opening the QA overlay sets `enabled = true`; closing it sets `enabled = false`. `enabled` is a visibility flag, not a permission gate.

## `window.__QA_LOG`

Capture-phase diagnostics bus with a 250-entry FIFO ring buffer.

| Method | Signature | Behavior |
|---|---|---|
| `push` | `push(entry)` | Appends one normalized entry and evicts the oldest at capacity |
| `subscribe` | `subscribe(fn)` | Registers a listener invoked with each committed entry |
| `flush` | `flush()` | Clears the buffer and the rendered log rows |
| `logs` | `logs()` | Returns a snapshot array of the current buffer |

Entry schema:

```json
{
  "seq": 1,
  "ts": "2026-11-20T00:00:00.000Z",
  "channel": "dom",
  "type": "click",
  "target": "dynamic-target-btn",
  "detail": { "valueLength": 0 },
  "trusted": true
}
```

| Field | Allowed values |
|---|---|
| `seq` | Monotonic integer |
| `ts` | ISO timestamp string |
| `channel` | `dom`, `shadow`, `iframe`, `route`, `chaos`, `error` |
| `type` | Short machine string such as `click`, `input`, `route-change`, `popup-open` |
| `target` | Selector or node identifier string |
| `detail` | Plain object containing metadata and masked lengths only |
| `trusted` | Boolean from `event.isTrusted` or `false` when synthesized internally |

Attribution uses `composedPath()[0]`, so an interaction inside an open shadow root is attributed to the real inner node rather than the host.

Redaction policy: raw trust-input values and raw form values never enter `detail`, the rendered rows, `logs()`, or clipboard output. Only masked lengths and non-sensitive metadata are recorded, and rendered text and copied text are redacted identically.

## `window.__QA_ROUTE_STATE`

Mirror of the current route state, replaced atomically on each transition.

```json
{
  "route": "dashboard",
  "params": {},
  "enteredAt": 0
}
```

| Field | Type | Notes |
|---|---|---|
| `route` | string | `dashboard`, `analytics`, `settings`, or `unknown` |
| `params` | object | Route parameters, empty object for canonical routes |
| `enteredAt` | number | Monotonic timestamp captured at entry |

The same shape is passed to `history.pushState(state, '', '#/<route>')`.

## `window.__QA_TRUST_ERROR_CODES`

Frozen enum object, readable at any time.

```js
window.__QA_TRUST_ERROR_CODES = Object.freeze({
  SYNTHETIC_VALUE_SETTER: 'ERR_TRUST_SYNTHETIC_SETTER',
  UNTRUSTED_EVENT: 'ERR_TRUST_UNTRUSTED_EVENT',
  CADENCE_VIOLATION: 'ERR_TRUST_CADENCE',
  ACCEPTED: 'OK_TRUSTED_INPUT'
});
```

| Key | Code | Trigger |
|---|---|---|
| `SYNTHETIC_VALUE_SETTER` | `ERR_TRUST_SYNTHETIC_SETTER` | Value written through the trapped `HTMLInputElement.prototype.value` setter |
| `UNTRUSTED_EVENT` | `ERR_TRUST_UNTRUSTED_EVENT` | Event delivered with `isTrusted === false` |
| `CADENCE_VIOLATION` | `ERR_TRUST_CADENCE` | Keystroke interval below the 50ms cadence threshold |
| `ACCEPTED` | `OK_TRUSTED_INPUT` | Trusted hardware keystroke inside the cadence window |

Cadence threshold: 50ms between keystrokes. Below that interval the write is rejected with `ERR_TRUST_CADENCE`.

## Custom DOM events

### `shadow-node-interact`

| Property | Value |
|---|---|
| Type | `CustomEvent` |
| Source | Inside the open shadow root of `<sandbox-shadow-card>` |
| `bubbles` | `true` |
| `composed` | `true` |
| `detail` | `{nodeId, action, valueLength, trusted}` |

The event crosses the shadow boundary, so a document-level listener receives it. `detail.valueLength` is a masked length, never the typed value.

## postMessage protocol

Every bridge message uses the same envelope:

```json
{
  "v": 1,
  "source": "sandbox-frame",
  "type": "sandbox-form-submit",
  "requestId": "req-1",
  "payload": {}
}
```

| Field | Allowed values |
|---|---|
| `v` | `1` |
| `source` | `parent` or `sandbox-frame` |
| `type` | `sandbox-form-submit` or `sandbox-form-ack` |
| `requestId` | Non-empty string correlating request and acknowledgement |
| `payload` | Object, shape depends on `type` |

### Iframe to parent: `sandbox-form-submit`

```json
{
  "v": 1,
  "source": "sandbox-frame",
  "type": "sandbox-form-submit",
  "requestId": "req-1",
  "payload": { "fieldName": "report-recipient", "valueLength": 6, "submittedAt": 0 }
}
```

`payload.fieldName` is a field identifier, `payload.valueLength` is a masked length, and `payload.submittedAt` is a timestamp. The raw field value is never transmitted.

### Parent to iframe: `sandbox-form-ack`

```json
{
  "v": 1,
  "source": "parent",
  "type": "sandbox-form-ack",
  "requestId": "req-1",
  "payload": { "requestId": "req-1", "accepted": true, "reason": "accepted" }
}
```

Ack reasons:

| Reason | Meaning |
|---|---|
| `accepted` | Envelope valid, submission accepted |
| `validation_error` | Envelope valid, payload failed validation |
| `malformed` | Envelope or payload shape invalid |
| `unexpected_source` | Sender is not the expected iframe window |

Parent-side validation rules:

1. `event.source === iframe.contentWindow` is required before any parsing.
2. The envelope must carry the exact frozen shape and a numeric `v` of `1`.
3. Malformed and unexpected-source messages are ignored without throwing, and without breaking the surrounding listener.
4. Sensitive data is never posted with a wildcard target origin.

## Profile form contract

| Selector | Role |
|---|---|
| `data-qa="profile-form"` | Form root |
| `data-qa="profile-name"` | Name field |
| `data-qa="profile-email"` | Email field |
| `data-qa="profile-submit"` | Submit control |
| `data-qa="form-status"` | Status region, `role="status"` and `aria-live="polite"` |

States:

| State | Trigger |
|---|---|
| `idle` | Initial or after route reset |
| `loading` | Submit accepted, 300ms client-side window |
| `success` | Non-empty name and email matching the frozen simple pattern |
| `validation_error` | Empty name or invalid email |

Codes:

| Code | Condition |
|---|---|
| `ERR_PROFILE_NAME_REQUIRED` | Name is empty after trimming |
| `ERR_PROFILE_EMAIL_INVALID` | Email does not match the frozen simple pattern |
| `OK_PROFILE_SAVED` | Success |

No network request and no persistence occur in any state. Leaving the route resets the form to `idle`.

## Modal contract

| Property | Value |
|---|---|
| Element | `#demo-modal` |
| Role | `dialog` |
| `aria-modal` | `true` |
| Accessible name | `aria-labelledby="demo-modal-title"` |
| Initial focus | Modal close control |
| Escape | Closes the modal |
| Focus trap | Tab and Shift+Tab stay inside the dialog |
| Auto-dismiss | 8000ms after open |
| Focus restore | Returns focus to the invoking control on close |

## Event log controls

| Selector | Contract |
|---|---|
| `#event-log` | `role="log"`, `data-qa="event-log"` |
| `data-qa="event-log-row"` | One rendered row per entry, capped at 250 |
| `#event-log-filter-channel` | `data-qa="event-log-filter-channel"` channel filter |
| `#event-log-search` | `data-qa="event-log-search"` text filter |
| `#event-log-copy` | `data-qa="event-log-copy"` copies redacted log text |
| `#event-log-size-toggle` | `data-qa="event-log-size-toggle"` cycles compact, normal, expanded |

All five controls are keyboard reachable and visibly focused when the drawer is revealed.

## QA reveal mechanism

| Item | Value |
|---|---|
| Query parameter | `?qa=1` |
| Shortcut | `Alt+Shift+Q` |
| Shortcut event code | `KeyQ` |
| Modifier requirements | `altKey: true`, `shiftKey: true`, `ctrlKey: false`, `metaKey: false`, `repeat: false` |
| Listener | `document` capture-phase `keydown` |
| Dataset key | `document.documentElement.dataset.qaOverlay` |
| Dataset values | `open`, `closed` |
| Default | `closed` |

The shortcut works from any app DOM node including inside the open shadow root. It does not fire from inside the iframe document. Opening via shortcut stores `document.activeElement`, focuses the first focusable control in the diagnostics drawer, and sets `window.chaos.enabled = true`. Escape when the drawer is open restores the stored element if still connected, otherwise `body`, sets `window.chaos.enabled = false`, and returns `qaOverlay` to `closed`. Loading with `?qa=1` opens the drawer without transferring focus and still sets `enabled = true`.
