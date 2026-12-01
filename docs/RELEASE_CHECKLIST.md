# Release Checklist

Run from the repository root. Every item must be verified against the current working tree, not against memory.

## Contract freeze

- [ ] `data-qa="dynamic-target-btn"` resolves to one element on the dashboard route.
- [ ] `data-qa="dynamic-target-input"` resolves to one element on the dashboard route.
- [ ] `data-qa="secret-target-slot"` exists from first paint and holds at most one injected child.
- [ ] `#secret-target-btn` is absent before 3000ms and appears exactly once at or after 3000ms.
- [ ] `<sandbox-shadow-card>` keeps `mode: "open"` and a queryable `shadowRoot`.
- [ ] `shadow-node-interact` detail is `{nodeId, action, valueLength, trusted}` with `bubbles` and `composed` true.
- [ ] `sandbox-form-submit` and `sandbox-form-ack` envelopes match `{v:1, source, type, requestId, payload}`.
- [ ] Ack reasons are limited to `accepted`, `validation_error`, `malformed`, `unexpected_source`.
- [ ] Malformed and unexpected-source messages are ignored without exceptions.
- [ ] Routes `dashboard`, `analytics`, `settings`, `unknown` update view, title, navigation, focus, announcer, and `window.__QA_ROUTE_STATE`.
- [ ] `#/dashboard`, `#/analytics`, `#/settings`, and `#/<unknown>` all render without network access.
- [ ] `history.pushState({route, params, enteredAt}, '', '#/<route>')` and the hash fallback rebuild identical state.
- [ ] Combobox exposes `role="combobox"`, `aria-expanded`, `aria-activedescendant`, `role="listbox"`, `role="option"`, `aria-selected`.
- [ ] ArrowUp, ArrowDown, Enter, Escape, Tab, and outside-click close behave per contract.
- [ ] `window.__QA_TRUST_ERROR_CODES` is frozen and exposes `ERR_TRUST_SYNTHETIC_SETTER`, `ERR_TRUST_UNTRUSTED_EVENT`, `ERR_TRUST_CADENCE`, `OK_TRUSTED_INPUT`.
- [ ] Cadence threshold remains 50ms.
- [ ] `window.__QA_LOG` exposes `push`, `subscribe`, `flush`, `logs`, and keeps a 250-entry FIFO.
- [ ] Log channels remain `dom`, `shadow`, `iframe`, `route`, `chaos`, `error`.
- [ ] Log entries carry `{seq, ts, channel, type, target, detail, trusted}` with masked lengths only.

## QA reveal

- [ ] Default load sets `document.documentElement.dataset.qaOverlay` to `closed`.
- [ ] `?qa=1` opens the drawer on load without transferring focus.
- [ ] `Alt+Shift+Q` toggles the drawer from app DOM and from inside the open shadow root.
- [ ] `Alt+Shift+Q` does not fire from inside the iframe document.
- [ ] Shortcut requires code `KeyQ`, alt true, shift true, ctrl false, meta false, repeat false.
- [ ] Escaping an open drawer restores focus to the stored element, or `body` when disconnected.
- [ ] QA surfaces are present in the DOM with the `hidden` attribute, never lazily mounted.
- [ ] `window.chaos.enabled` is `false` by default and tracks reveal state.

## Product surfaces

- [ ] Dashboard renders KPI cards, dynamic action card, activity feed, and notifications.
- [ ] Analytics renders the metrics chart shell, shadow partner widget, and iframe report.
- [ ] Settings renders the profile form, combobox, trust input, and account actions.
- [ ] Unknown route renders a product-style not found view with the frozen title.
- [ ] Header exposes brand, primary navigation, and a plain link to `#/settings` named `Account settings`.

## Forms, modal, and logging

- [ ] Profile form states are `idle`, `loading`, `success`, `validation_error`.
- [ ] Loading lasts 300ms; codes are `ERR_PROFILE_NAME_REQUIRED`, `ERR_PROFILE_EMAIL_INVALID`, `OK_PROFILE_SAVED`.
- [ ] `data-qa="form-status"` is `role="status"` with `aria-live="polite"`.
- [ ] `#demo-modal` is `role="dialog"`, `aria-modal="true"`, labelled by `#demo-modal-title`, traps focus, closes on Escape, restores focus.
- [ ] Modal auto-dismisses at 8000ms.
- [ ] `#event-log` is `role="log"` with rows `data-qa="event-log-row"`.
- [ ] `#event-log-filter-channel`, `#event-log-search`, `#event-log-copy`, `#event-log-size-toggle` are keyboard operable and accessible.
- [ ] Copied log text and rendered log text are redacted identically.

## Presentation quality

- [ ] Default render shows no tester vocabulary in visible text.
- [ ] No emojis and no em dashes in markup, styles, scripts, or copy.
- [ ] No external fonts, assets, images, or scripts.
- [ ] No layout shift from the 3000ms injection or the 8000ms modal dismissal.
- [ ] No build step required and `file://` launch intact.

## Verification gates

- [ ] `bash tests/run_tests.sh` exits `0`.
- [ ] `python3 tests/audit_offline.py` reports zero findings.
- [ ] `python3 tests/test_docs_contract.py` reports zero findings.
- [ ] `python3 tests/test_performance.py` reports zero budget violations.
- [ ] Documentation values match `tests/fixtures/selector_contract.json`.
- [ ] Embedded `id="product-content"` JSON matches `tests/fixtures/product_content.json`.
- [ ] [RELEASE_STATUS.md](../RELEASE_STATUS.md) reflects the shipped state.
