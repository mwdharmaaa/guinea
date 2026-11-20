# Chaos Engineering Guide

The Chaos Control Panel tests your extension's error recovery:
1. **Sudden Modal Overlay**: Verifies that your automation does not hang indefinitely when blocked by an unexpected dialog.
2. **DOM Card Mutation**: Reorders card elements using Fisher-Yates shuffle to ensure your scripts do not rely on fragile `:nth-child()` positional selectors.
3. **Stealth Click Shield**: Intercepts clicks aimed at the primary submit button to test hit-testing assertions (`document.elementFromPoint`).
