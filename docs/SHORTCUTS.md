# Keyboard Shortcuts

Every interactive surface in Northstar Workspace is operable from the keyboard with visible focus. This page lists the frozen shortcut contract and the per-surface key map.

## QA overlay

| Shortcut | Behavior |
|---|---|
| `Alt+Shift+Q` | Toggles the diagnostics drawer: opens when `qaOverlay` is `closed`, closes when it is `open` |
| `Escape` | Closes the drawer when open and restores focus to the invoking control |

Shortcut requirements:

| Requirement | Value |
|---|---|
| Event type | `keydown` |
| Listener phase | `document` capture |
| `event.code` | `KeyQ` |
| `event.altKey` | `true` |
| `event.shiftKey` | `true` |
| `event.ctrlKey` | `false` |
| `event.metaKey` | `false` |
| `event.repeat` | `false` |

The combination is deliberately strict. Holding the keys does not retrigger, adding Control or Meta cancels it, and the shortcut works from any application DOM node including inside the open shadow root. It does not fire from inside the iframe document, because that document listens separately.

Opening through the shortcut stores `document.activeElement`, moves focus to the first focusable control in the drawer, and sets `window.chaos.enabled = true`. Closing sets `window.chaos.enabled = false` and restores focus to the stored element when it is still connected, otherwise to `body`. Loading with `?qa=1` opens the drawer on first paint without transferring focus.

## Global keys

| Key | Behavior |
|---|---|
| `Escape` | Closes the active surface: open modal, open combobox listbox, or open diagnostics drawer |
| `Tab` | Moves focus forward; stays inside an open modal |
| `Shift+Tab` | Moves focus backward; stays inside an open modal |
| `Enter` | Activates the focused control |
| `Space` | Activates the focused button |

## Primary navigation and account link

| Key | Behavior |
|---|---|
| `Tab` | Reaches the skip link, brand, each navigation link, and the account link |
| `Enter` | Activates the focused link and runs the route transition |
| `Tab` from the last header control | Moves into the main route view |

Route transitions move focus to `#route-heading` and announce the new title through `#route-announcer`.

## WAI-ARIA combobox

The trigger exposes `role="combobox"` with `aria-expanded` and `aria-activedescendant`. The popup exposes `role="listbox"` and every item exposes `role="option"` with `aria-selected`.

| Key | Behavior |
|---|---|
| `ArrowDown` | Opens the listbox when closed, otherwise moves the active option forward |
| `ArrowUp` | Moves the active option backward |
| `Enter` | Selects the active option, closes the listbox, updates the trigger label |
| `Escape` | Closes the listbox without changing the selection |
| `Tab` | Closes the listbox and moves focus to the next control |
| Click outside | Closes the listbox |

`aria-activedescendant` always points at the visually active option, and `aria-selected` is set only on the committed option.

## Modal dialog

| Key | Behavior |
|---|---|
| `Tab` | Cycles within the dialog |
| `Shift+Tab` | Cycles backward within the dialog |
| `Escape` | Closes the dialog immediately |
| `Enter` or `Space` on the focused close control | Closes the dialog |

The dialog opens with focus on its close control, traps focus while open, auto-dismisses after 8000ms, and restores focus to the invoking control on close.

## Profile form

| Key | Behavior |
|---|---|
| `Tab` | Name field, email field, submit control, then status region semantics |
| `Enter` in a text field | Submits the form |
| `Enter` or `Space` on the submit control | Submits the form |

Submitting produces a 300ms `loading` state followed by `success` or `validation_error`. The status is announced through `role="status"` with `aria-live="polite"`.

## Event log controls

All controls live inside the diagnostics drawer and are reachable once the drawer is revealed.

| Control | Keyboard behavior |
|---|---|
| `#event-log-filter-channel` | Themed select control: arrows change the channel filter |
| `#event-log-search` | Typing filters rows; standard text editing keys apply |
| `#event-log-copy` | `Enter` or `Space` copies redacted log text |
| `#event-log-size-toggle` | `Enter` or `Space` cycles compact, normal, and expanded |

## Click shield alternative path

The chaos shield can intercept pointer clicks on the primary action. The same action remains reachable through keyboard activation and through its programmatic handle, so no keyboard user reaches a dead end.
