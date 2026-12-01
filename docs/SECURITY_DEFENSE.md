# Security Defense

The application is a sealed offline exhibit that must look realistic without ever becoming a real data capture surface. This page documents the defensive controls and the audits that enforce them.

## Offline sealing

| Vector | Status |
|---|---|
| HTTP, HTTPS, WebSocket, EventSource | Absent |
| `fetch`, `XMLHttpRequest`, `navigator.sendBeacon` | Absent |
| Service worker registration | Absent |
| Remote fonts, images, scripts, styles | Absent |
| `link` preload, preconnect, dns-prefetch, modulepreload, icon to remote origins | Absent |
| `img`, `source`, `object`, `embed`, media `src` pointing off-file | Absent |
| CSS `@import` and remote `url()` | Absent |
| Form `action` | Absent |
| `meta` refresh and `base href` | Absent |
| `window.open` and location navigation to remote origins | Absent |

`tests/audit_offline.py` performs two passes: a static scan of `index.html` for every vector above, and a runtime pass inside headless Chrome that records actual network activity. Any non-local reference or runtime request is a hard failure, not a warning.

## No sensitive capture

- No password field, no card field, and no sensitive `autocomplete` values exist in the document.
- No form action and no submit transport: profile submission is purely client-side.
- No embedded credentials, tokens, or API keys exist in markup, scripts, or the embedded product JSON.
- The only text inputs are the profile name and email, the trust input, the log search, and the iframe report field. None of them transmit or persist their values.

## No persistent sensitive storage

The audit checks `localStorage`, `sessionStorage`, cookies, IndexedDB, Cache API, and `window.name`. The application writes none of them, and the audit fails if any user input, credential, token, or secret appears in any of those stores after interaction.

Reloading always returns to the deterministic demonstration state because all state is seeded in memory.

## Trust input defenses

The trust input exists to demonstrate the difference between trusted hardware input and synthetic script writes.

| Defense | Detection | Result |
|---|---|---|
| Value setter trap | Write routed through `HTMLInputElement.prototype.value` | `ERR_TRUST_SYNTHETIC_SETTER` |
| Trust flag | Event with `isTrusted === false` | `ERR_TRUST_UNTRUSTED_EVENT` |
| Cadence check | Consecutive keystroke interval below 50ms | `ERR_TRUST_CADENCE` |
| Accepted path | Trusted keystroke within cadence | `OK_TRUSTED_INPUT` |

The codes are exposed as a frozen enum at `window.__QA_TRUST_ERROR_CODES` so suites assert stable machine strings rather than message text:

```js
window.__QA_TRUST_ERROR_CODES = Object.freeze({
  SYNTHETIC_VALUE_SETTER: 'ERR_TRUST_SYNTHETIC_SETTER',
  UNTRUSTED_EVENT: 'ERR_TRUST_UNTRUSTED_EVENT',
  CADENCE_VIOLATION: 'ERR_TRUST_CADENCE',
  ACCEPTED: 'OK_TRUSTED_INPUT'
});
```

Cadence threshold: 50ms.

## Data exposure controls

Detail objects, rendered log rows, `logs()` snapshots, and clipboard output carry metadata and masked lengths only. Raw trust-input values and raw form values never enter the diagnostics pipeline. Rendering and copying share one redaction path, so a copied log can never contain more than the rendered row.

## Cross-document messaging

The iframe bridge applies three rules:

1. Validate the sender window identity (`event.source === iframe.contentWindow`) before parsing.
2. Validate the envelope shape `{v:1, source, type, requestId, payload}` and ignore malformed or unexpected-source messages without throwing.
3. Never post sensitive data with a wildcard target origin.

Under `file://` the origin is opaque or null, so the contract validates the source window and envelope rather than trusting an origin string. The bridge payload schema carries field names, masked lengths, and timestamps only, never raw field values.

## Click shield and keyboard parity

The chaos shield is a pointer interception surface, not an access control primitive. Keyboard activation and the programmatic handle both remain available, so the shield never creates an assistive-technology dead end.

## Supply chain posture

There are no third-party dependencies, no package manifest, no installed modules, and no build step. The entire deliverable is one authored file plus tests and documentation, which removes the dependency-confusion and lifecycle-script attack surface entirely.

## Copy hygiene

The visible copy audit rejects automation-tester vocabulary in the default rendered view, including the terms sandbox, challenge, QA playground, punching bag, chaos panel, trap, and debug console. Product framing uses dashboard, analytics, settings, activity, notifications, diagnostics, and scenario controls instead. This is a realism control: the shell must read as a product on first paint.

## Reporting a problem

A security regression is any of the following:

- An external reference or runtime network attempt.
- A sensitive value written to persistent storage.
- A raw input value appearing in a log entry, rendered row, or copied log.
- A postMessage handler that throws on malformed input, or posts sensitive data with a wildcard target origin.
- Removal or weakening of a trust check or cadence rejection.

Report it by adding a failing assertion to the relevant suite before changing runtime behavior.
