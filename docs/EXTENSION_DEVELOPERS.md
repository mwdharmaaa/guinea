# Extension Developers Guide

## Tips for Testing Browser Extensions

1. **Selector Resilience**:
   Avoid fragile CSS classes like `.btn-dyn-xyz`. Target invariant attributes like `[data-qa="dynamic-target-btn"]` or ARIA roles `[role="button"]`.

2. **Shadow DOM Penetration**:
   Standard `document.querySelector` stops at shadow root boundaries. Use `element.shadowRoot.querySelector(...)` or deep piercing queries.

3. **Iframe Isolation**:
   Access embedded forms using `iframe.contentDocument` or parent-child messaging contracts.

4. **Keystroke Authenticity**:
   Avoid direct property assignment (`input.value = ...`). Emulate genuine user typing via Chrome DevTools Protocol (`Input.dispatchKeyEvent`) or hardware events.
