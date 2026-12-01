# Deterministic In-Memory Data Model

## 1. Scope

Northstar Workspace is a single-file, client-only product shell. This document defines the only data layer it has: a deterministic in-memory seed store executed in the page runtime. There is no database server, no SQL schema, no migrations, no ORM, and no network API. Every value rendered by the application is produced by the seed store on load.

The data layer exists to satisfy three obligations at once:

1. Render a believable product surface (workspace identity, dashboard metrics, projects, analytics series, activity feed, notifications, account settings).
2. Stay byte-stable across reloads so automated assertions never flake on generated content.
3. Never capture or persist credentials, tokens, user input, or secret values.

The canonical serialized form of the seed store is `tests/fixtures/product_content.json`. The page embeds an identical copy in `<script id="product-content" type="application/json">`. A contract test asserts the two documents are structurally equal, so the fixture and the runtime can never drift.

## 2. Storage Guarantees

| Surface | Usage | Rationale |
|---|---|---|
| In-memory JS objects | All entity state | Deterministic, disposable on reload |
| `localStorage` | Not used | No persistent sensitive surface |
| `sessionStorage` | Not used | No persistent sensitive surface |
| Cookies | Not used | No tracking, no session identity |
| IndexedDB | Not used | No durable store |
| Cache API | Not used | No service worker, no offline cache writes |
| `window.name` | Not used | Not a covert storage channel |

Fresh load always returns to the deterministic anonymous demo state. Submitting the profile form does not create an account and does not persist anything: the success path mutates in-memory presentation state only. No password field, no card field, and no sensitive autocomplete value exists in the document.

## 3. Content Keys and Entity Mapping

`tests/fixtures/product_content.json` exports a frozen key set. Each key maps to exactly one entity family in the seed store.

| Content key | Shape | Entity |
|---|---|---|
| `brand.name` | string | Workspace identity label |
| `brand.tagline` | string | Workspace identity supporting line |
| `nav.items[]` | `{route, label}[]` | Primary navigation, one entry per known route |
| `dashboard.kpis[]` | `DashboardMetric[]` | Dashboard metric cards |
| `dashboard.rows[]` | `Project[]` projection | Dashboard work table |
| `analytics.series[]` | `AnalyticsSeriesPoint[]` | Analytics chart shell data |
| `activity.events[]` | `ActivityEvent[]` | Activity feed on the dashboard |
| `notifications[]` | `Notification[]` | Notification list |
| `user.profile` | `UserProfile` | Account identity shown in the header affordance and settings view |
| `empty_states{}` | keyed strings | Copy for zero-row and zero-result surfaces |
| `error_states{}` | keyed strings | Copy for unknown route and failed form submission |
| `form_states{}` | keyed strings | Copy for `idle`, `loading`, `success`, `validation_error` |
| `qa_surfaces{}` | keyed strings | Product-framed labels for the diagnostics drawer, scenario controls, live inspector, and event log |
| `modal{}` | title, body, controls | Modal dialog copy |
| `event_log{}` | labels, filters, placeholders | Event log surface copy |
| `route_titles{}` | `{dashboard, analytics, settings, unknown}` | Document title per route |

## 4. Entities

### 4.1 Workspace

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier |
| `name` | string | Mirrors `brand.name` |
| `tagline` | string | Mirrors `brand.tagline` |
| `plan` | enum `starter` / `team` / `scale` | Presentation only |
| `region` | string | Display label, no real residency logic |
| `locale` | string | Pinned `en-US` |
| `timeZone` | string | Pinned `UTC` |
| `memberCount` | integer | Derived from `Project.members` union |
| `createdAt` | ISO 8601 string | Fixed epoch, not `Date.now()` |

Root aggregate. Owns `UserProfile`, `SettingsProfile`, `Project[]`, `DashboardMetric[]`, `AnalyticsSeriesPoint[]`, `ActivityEvent[]`, and `Notification[]` by value, not by reference into storage.

### 4.2 UserProfile

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier |
| `displayName` | string | Initial value for `data-qa='profile-name'` |
| `email` | string | Initial value for `data-qa='profile-email'` |
| `initials` | string | Derived from `displayName`, used by the account affordance |
| `role` | string | Display label only, no authorization semantics |
| `avatarColor` | string | Hex token, no remote image fetch |

Serialized under `user.profile`. Carries display identity only: no token, no credential, no authentication claim.

### 4.3 SettingsProfile

| Field | Type | Notes |
|---|---|---|
| `userId` | string | Foreign key to `UserProfile.id` |
| `displayName` | string | Editable through the profile form |
| `email` | string | Editable through the profile form |
| `timeZone` | string | Selected through the WAI-ARIA combobox |
| `digestFrequency` | enum `off` / `daily` / `weekly` | Selected through the combobox |
| `defaultRoute` | enum route name | Landing route preference, in-memory only |

`SettingsProfile` is the editing projection of `UserProfile`. The profile form binds to it, and route change discards uncommitted edits (see Section 8).

### 4.4 Project

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier, never reordered by chaos mutation |
| `name` | string | Row label |
| `owner` | string | Member display name |
| `status` | enum `on_track` / `at_risk` / `paused` / `shipped` | Drives the status chip |
| `progress` | integer 0 to 100 | Rendered as a determinate bar |
| `dueDate` | ISO 8601 date string | Fixed values, no relative computation |
| `tags` | string[] | Neutral monochrome chips |
| `memberIds` | string[] | Display only, no permissions |

Projects populate `dashboard.rows[]`. The Fisher-Yates mutation action permutes the rendered order of project cards only. It never rewrites `id`, so identity mapping from a mutated node back to `Project.id` stays stable for automated resolution.

### 4.5 DashboardMetric

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier |
| `label` | string | KPI heading |
| `value` | string | Preformatted, avoids locale drift |
| `unit` | string or null | Suffix label |
| `delta` | string | Preformatted change indicator |
| `trend` | enum `up` / `down` / `flat` | Drives the direction glyph |
| `period` | string | Comparison window label |
| `caption` | string | Supporting line |

Serialized under `dashboard.kpis[]`. Order is fixed by array index.

### 4.6 AnalyticsSeriesPoint

| Field | Type | Notes |
|---|---|---|
| `seriesId` | string | Groups points into one series |
| `label` | string | Series legend label |
| `unit` | string | Value unit |
| `points[]` | `{bucket, value}[]` | `bucket` is a fixed label, `value` is an integer |

Serialized as a flat `analytics.series[]` array. The chart shell renders geometry from these integer values. No random walk, no sampling, no live streaming source.

### 4.7 ActivityEvent

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier |
| `seq` | integer | Monotonic feed order |
| `ts` | ISO 8601 string | Fixed timestamp |
| `actor` | string | Member display name |
| `action` | string | Short verb phrase |
| `subject` | string | Object of the action |
| `summary` | string | One-line product copy |

Serialized under `activity.events[]`. This is product feed content, and it is distinct from the runtime event log defined in Section 9. Feed content is static seed data; log entries are produced by live interaction.

### 4.8 Notification

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable seed identifier |
| `title` | string | Notification heading |
| `body` | string | Notification detail line |
| `level` | enum `info` / `warning` / `success` | Drives the neutral chip variant |
| `createdAt` | ISO 8601 string | Fixed timestamp |
| `read` | boolean | Seed default, mutated in memory only |
| `targetRoute` | enum route name | Where the notification points |

Serialized under `notifications[]`. The `read` flag lives in memory and resets to its seed value on reload because nothing is written to storage.

## 5. Determinism Rules

1. No `Math.random` anywhere in content generation. Randomized behavior is confined to the chaos actions, which permute existing nodes and never author new content.
2. No `Date.now()` or relative time formatting for seed values. Timestamps are fixed ISO strings; relative labels are preformatted strings in the fixture.
3. Locale and time zone are pinned (`en-US`, `UTC`), so no runtime locale can reshape a rendered number.
4. Array order in the fixture is the authoritative render order. Sorting is stable and keyed on explicit fields.
5. Identifiers are literal stable strings owned by the fixture. They are never derived from render order, array position, or a mutable counter, because frozen selector resolution depends on identity surviving reload, regeneration, and mutation.
6. Seeded state is deep-copied into the runtime store, so a mutation of one view cannot leak into the source snapshot used by reset.

## 6. Reset Semantics

`reset` restores the seed snapshot into the live store and re-renders the active route.

| Aspect | Behavior |
|---|---|
| Store content | Deep copy of the seed snapshot, identical to `tests/fixtures/product_content.json` |
| Entity identity | All `id` values restored verbatim, so selector resolution stays stable |
| Frozen selector elements | Never removed or re-created by reset |
| Active route | Preserved across reset |
| Profile form | Returns to `idle` with seed `SettingsProfile` values |
| Modal state | Not opened by reset; an open modal keeps its documented lifecycle unless closed |
| Notification `read` flags | Restored to seed values |
| Chaos `enabled` flag | Untouched by reset; it is owned by the QA reveal contract (see `docs/CHAOS_ENGINE.md`) |
| Persistence | No storage write of any kind |
| Network | No request of any kind |

Reset is invoked by a full page load and by the explicit reset control inside the revealed diagnostics drawer. Both paths must leave `window.__QA_ROUTE_STATE` consistent with the currently rendered route.

## 7. Route-to-State Mapping

Routes are canonical hash URLs, safe under `file://` launch.

| Route | Hash URL | Document title | Active nav | View content | Form state |
|---|---|---|---|---|---|
| `dashboard` | `#/dashboard` | `Dashboard - Northstar Workspace` | Dashboard | KPI cards, project rows, activity feed, notifications | Reset to `idle` |
| `analytics` | `#/analytics` | `Analytics - Northstar Workspace` | Analytics | Metric chart shell, partner widget, embedded report | Reset to `idle` |
| `settings` | `#/settings` | `Settings - Northstar Workspace` | Settings | Profile form, time zone combobox, trusted input, account actions | Reset to `idle` |
| `unknown` | `#/<unknown>` | `Page not found - Northstar Workspace` | None | Product-style not found view with a link back to the dashboard | Reset to `idle` |

Route state shape is fixed:

```js
{ route: 'dashboard' | 'analytics' | 'settings' | 'unknown', params: {}, enteredAt: 0 }
```

`params` is an empty object for every frozen route. `enteredAt` is a transition marker: assertions check that it is present, that it is mirrored into `window.__QA_ROUTE_STATE`, and that it is rebuilt identically by the `pushState` fallback, never that it matches an absolute host time. Transitions call `history.pushState({route, params, enteredAt}, '', '#/<route>')`, resolve on `popstate` and `hashchange`, and fall back to `location.hash` rebuild if `pushState` throws. `window.__QA_ROUTE_STATE` mirrors the same object at all times.

Each route transition also focuses `#route-heading` and announces the route name through `#route-announcer` (`role="status"`, `aria-live="polite"`). Unknown or malformed hashes resolve to `unknown` deterministically rather than throwing.

## 8. Form State Lifecycle

The profile form (`data-qa='profile-form'`) is a deterministic four-state machine surfaced through `data-qa='form-status'` (`role="status"`, `aria-live="polite"`).

| State | Trigger | Rendered status |
|---|---|---|
| `idle` | Initial render, route enter, route change, reset | Neutral hint copy from `form_states.idle` |
| `loading` | Valid submit, held for exactly `profileSubmitLoadingMs` (300ms) | Loading copy from `form_states.loading` |
| `success` | Loading elapsed, name non-empty, email matches the frozen simple pattern | `OK_PROFILE_SAVED` copy from `form_states.success` |
| `validation_error` | Name empty or email invalid | `ERR_PROFILE_NAME_REQUIRED` or `ERR_PROFILE_EMAIL_INVALID` copy from `form_states.validation_error` |

Rules:

1. Submission is entirely client-side. No `fetch`, no `XMLHttpRequest`, no `sendBeacon`, no form `action`, no navigation.
2. Validation error codes are stable machine strings. Human-facing copy is separate, sourced from `form_states`.
3. Route change resets the form to `idle`, restores seed `SettingsProfile` values, clears status text, and cancels any pending loading timer so a late completion cannot write status into a different route.
4. Form input values are never copied into the event log, into `logs()`, or into copied log output. Log detail stores masked lengths only.
5. The trusted input (`data-qa='dynamic-target-input'`) is a separate control from the profile form. It validates event trust and keystroke cadence, and it likewise records only masked lengths.

## 9. Event Log Store

The runtime log bus is `window.__QA_LOG`, and it is framed in the UI as product diagnostics.

Entry schema:

```js
{ seq: 0, ts: 0, channel: 'dom', type: '', target: '', detail: {}, trusted: true }
```

| Field | Notes |
|---|---|
| `seq` | Monotonic integer assigned at push time |
| `ts` | Entry timestamp marker, asserted for ordering and monotonicity only |
| `channel` | One of `dom`, `shadow`, `iframe`, `route`, `chaos`, `error` |
| `type` | Short machine string such as `click`, `input`, `route_change` |
| `target` | Attributed node identity resolved through `composedPath()[0]` for shadow-originated events |
| `detail` | Non-sensitive metadata, including masked `valueLength` |
| `trusted` | Snapshot of `event.isTrusted` |

Capacity is a 250-entry ring buffer. Eviction is FIFO: the oldest entry is dropped when a 251st entry arrives, and the rendered log node count never exceeds 250.

Redaction policy is enforced at write time and again at copy time:

1. Raw input values, form values, and trust-input text are never stored.
2. Detail objects carry `valueLength` and other non-sensitive metadata only.
3. Copied log output uses the same redaction as rendered rows, so clipboard inspection cannot recover input.
4. Credentials, tokens, and profile email values are never written to a log entry.

## 10. Timing Constants

| Constant | Value | Used by |
|---|---|---|
| `secretInjectionMs` | 3000 | Single deferred injection of `#secret-target-btn` into the pre-reserved `data-qa='secret-target-slot'` |
| `modalAutoDismissMs` | 8000 | Modal auto-dismiss and focus restore |
| `profileSubmitLoadingMs` | 300 | Profile form `loading` hold |
| `timingToleranceMs` | 250 | Upper tolerance applied by timing assertions |

The canonical values live in `tests/fixtures/selector_contract.json`. This document mirrors them for review, and the documentation contract test asserts parity, so no timing change can land without a documentation update.

## 11. Invariants Verified by Tests

1. Embedded `script#product-content` JSON equals `tests/fixtures/product_content.json`.
2. Every content key listed in Section 3 is present with the documented shape.
3. Reload, identifier regeneration, and chaos mutation never change entity `id` values, so frozen selectors still resolve exactly once when contractually available.
4. Reset restores the seed snapshot without removing any frozen selector element.
5. Route change always yields the documented title, active nav state, heading focus, announcement text, and `window.__QA_ROUTE_STATE`.
6. Profile form submission never leaves the local page and never writes to storage.
7. Log entries, `logs()` output, and copied output never contain raw input or form values.
8. No storage API is invoked for credentials, tokens, user input, or secrets.

## 12. Related Documents

- `docs/ARCHITECTURE.md`: module layout and rendering pipeline.
- `docs/SELECTORS_GUIDE.md`: frozen selector inventory.
- `docs/API_REFERENCE.md`: public runtime handles including route state and log bus.
- `docs/CHAOS_ENGINE.md`: chaos actions, enabled flag semantics, and mutation identity guarantees.
- `docs/SECURITY_DEFENSE.md`: offline guarantees and persistence prohibitions.
- `docs/TESTING_STRATEGIES.md`: how the suites above are executed.
