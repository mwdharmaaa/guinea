# Chaos Engine

The chaos engine injects realistic interruptions into the product shell so automation and extension harnesses can prove they recover instead of hanging. It is exposed as `window.chaos` and is always available, including before the diagnostics drawer is revealed.

## Handle semantics

```js
window.chaos = {
  enabled: false,
  actions: {
    popup: function () {},
    mutate: function () {},
    shield: function () {}
  }
};
```

| Member | Default | Contract |
|---|---|---|
| `enabled` | `false` | Gates visible QA controls only |
| `actions.popup` | present | Opens the modal interruption |
| `actions.mutate` | present | Applies the Fisher-Yates card mutation |
| `actions.shield` | present | Toggles the click shield |

`enabled` reflects reveal state, not permission. `popup`, `mutate`, and `shield` are callable at any time, before or after reveal, and they remain callable while `enabled` is `false`. Revealing the QA overlay through `?qa=1` or `Alt+Shift+Q` sets `enabled = true`; closing the overlay sets it back to `false`. No action changes `enabled` on its own.

Because the actions are unconditionally callable, automated suites never need to interact with QA chrome to reach them.

## Action 1: popup

| Property | Value |
|---|---|
| Trigger | `window.chaos.actions.popup()` |
| Surface | `#demo-modal` |
| Role | `dialog` with `aria-modal="true"` |
| Accessible name | `aria-labelledby="demo-modal-title"` |
| Initial focus | Modal close control |
| Focus trap | Tab and Shift+Tab remain inside the dialog |
| Escape | Closes immediately |
| Auto-dismiss | 8000ms |
| Focus restore | Returns focus to the invoking control |

Observability: a `chaos` log entry is recorded when the modal opens and closes, and `#demo-modal` is queryable through the whole lifecycle. The 8000ms dismissal is measured with the shared 250ms timing tolerance.

## Action 2: mutate

| Property | Value |
|---|---|
| Trigger | `window.chaos.actions.mutate()` |
| Algorithm | Fisher-Yates shuffle over the dashboard card list |
| Effect | Visual order changes, element identity does not |
| Invariants | Every frozen `data-qa` hook keeps resolving to one authoritative element |

Observability: the shuffle emits a `chaos` log entry describing the number of reordered nodes. Because stable identity mapping is preserved, `[data-qa="dynamic-target-btn"]`, `[data-qa="dynamic-target-input"]`, and the other frozen hooks resolve identically before and after mutation. Repeated mutations must not grow the DOM node count or the listener count.

## Action 3: shield

| Property | Value |
|---|---|
| Trigger | `window.chaos.actions.shield()` |
| Effect | Transparent click shield overlays the primary action and swallows pointer clicks |
| Keyboard behavior | The underlying action stays reachable by keyboard |
| Programmatic behavior | The underlying action stays reachable through its handle |

Observability: the shield is a distinct element above the target, so hit-testing assertions such as `document.elementFromPoint` report the shield while active. Activation and deactivation each record a `chaos` log entry. Toggling repeatedly must not accumulate shield nodes.

## Logging

All three actions write to `window.__QA_LOG` on channel `chaos`. Entries follow the frozen schema `{seq, ts, channel, type, target, detail, trusted}`. Detail contains action names, counts, and durations only. Raw form values and raw trust-input values are never logged.

## Recommended harness sequence

1. Assert `window.chaos.enabled === false` on first load.
2. Call `window.chaos.actions.popup()` directly and assert the dialog opens, traps focus, auto-dismisses at 8000ms, and restores focus.
3. Call `window.chaos.actions.mutate()` and re-resolve every frozen selector.
4. Call `window.chaos.actions.shield()` and assert the shield intercepts a pointer click while the keyboard path and the programmatic handle still succeed.
5. Reveal the drawer with `?qa=1` or `Alt+Shift+Q`, assert `enabled === true`, inspect the rendered log rows, then close and assert `enabled === false`.

## Guardrails

- Actions are local and synchronous apart from the 8000ms dismissal.
- No action performs a network request.
- No action writes persistent state.
- No action removes, replaces, or renames a frozen selector.
